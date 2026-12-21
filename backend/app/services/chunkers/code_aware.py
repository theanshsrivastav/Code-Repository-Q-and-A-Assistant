"""Tree-sitter code-aware chunker for Python repositories."""

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

from app.services.chunkers.base import CodeChunk, build_embed_text, make_chunk_id

_PY_LANGUAGE = Language(tspython.language())
_DEF_TYPES = {"function_definition", "class_definition", "decorated_definition"}


def _make_parser() -> Parser:
    return Parser(_PY_LANGUAGE)


def _node_line_range(node: Node) -> tuple[int, int]:
    """Return 1-based inclusive (start_line, end_line) for a tree-sitter node."""
    return node.start_point[0] + 1, node.end_point[0] + 1


def _unwrap_definition(node: Node) -> Node:
    """Return the underlying class/function node if wrapped in decorators."""
    if node.type == "decorated_definition":
        inner = node.child_by_field_name("definition")
        if inner is not None:
            return inner
    return node


def _symbol_name(def_node: Node) -> str | None:
    name_node = def_node.child_by_field_name("name")
    if name_node is None or name_node.text is None:
        return None
    return name_node.text.decode("utf-8", errors="replace")


def _extract_docstring_end_line(body_node: Node) -> int | None:
    """If the first statement in a class/function body is a string, return its end line."""
    for child in body_node.named_children:
        if child.type == "comment":
            continue
        if child.type == "expression_statement" and child.named_children:
            first = child.named_children[0]
            if first.type == "string":
                return first.end_point[0] + 1
        break
    return None


def _is_method_def(node: Node) -> bool:
    inner = _unwrap_definition(node)
    return inner.type == "function_definition"


class CodeAwareChunker:
    """Chunks Python code by classes, methods, functions, and module-level blocks."""

    def __init__(self, max_chunk_chars: int = 2400) -> None:
        self.max_chunk_chars = max_chunk_chars
        self._parser = _make_parser()

    def chunk_file(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        content: str,
    ) -> list[CodeChunk]:
        """Parse Python source with tree-sitter and emit semantic chunks."""
        lines = content.splitlines()
        if not lines:
            return []

        tree = self._parser.parse(content.encode("utf-8"))
        root = tree.root_node

        chunks: list[CodeChunk] = []
        module_buffer_lines: list[int] = []

        def flush_module_buffer() -> None:
            if not module_buffer_lines:
                return
            non_empty = [ln for ln in module_buffer_lines if lines[ln - 1].strip()]
            module_buffer_lines.clear()
            if not non_empty:
                return
            start_line = non_empty[0]
            end_line = non_empty[-1]
            text = "\n".join(lines[start_line - 1 : end_line])
            chunks.append(
                self._make_chunk(
                    repo, commit, path, language, None, "module", start_line, end_line, text
                )
            )

        cursor_line = 1
        for child in root.named_children:
            start_line, end_line = _node_line_range(child)
            if child.type in _DEF_TYPES:
                # Preserve any gap lines before the definition as module code.
                while cursor_line < start_line:
                    module_buffer_lines.append(cursor_line)
                    cursor_line += 1
                flush_module_buffer()

                inner = _unwrap_definition(child)
                if inner.type == "class_definition":
                    chunks.extend(
                        self._chunk_class(repo, commit, path, language, lines, child, inner)
                    )
                else:
                    name = _symbol_name(inner)
                    chunks.extend(
                        self._chunk_function(
                            repo, commit, path, language, lines, child, inner, name, "function"
                        )
                    )
                cursor_line = end_line + 1
            else:
                while cursor_line <= end_line:
                    module_buffer_lines.append(cursor_line)
                    cursor_line += 1

        while cursor_line <= len(lines):
            module_buffer_lines.append(cursor_line)
            cursor_line += 1
        flush_module_buffer()

        return chunks

    def _chunk_class(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        lines: list[str],
        outer_node: Node,
        class_node: Node,
    ) -> list[CodeChunk]:
        """Emit class signature+docstring as one chunk and each method separately."""
        results: list[CodeChunk] = []
        class_name = _symbol_name(class_node) or "AnonymousClass"
        start_line, class_end = _node_line_range(outer_node)
        body = class_node.child_by_field_name("body")

        if body is None:
            text = "\n".join(lines[start_line - 1 : class_end])
            return [
                self._make_chunk(
                    repo, commit, path, language, class_name, "class", start_line, class_end, text
                )
            ]

        doc_end = _extract_docstring_end_line(body)
        header_end = doc_end if doc_end is not None else body.start_point[0] + 1
        method_nodes = [c for c in body.named_children if _is_method_def(c)]
        if method_nodes:
            first_method_start = method_nodes[0].start_point[0] + 1
            header_end = min(max(header_end, start_line), first_method_start - 1)
            if header_end < start_line:
                header_end = start_line
        else:
            header_end = class_end

        header_text = "\n".join(lines[start_line - 1 : header_end])
        results.append(
            self._make_chunk(
                repo, commit, path, language, class_name, "class", start_line, header_end, header_text
            )
        )

        for method_outer in method_nodes:
            method_inner = _unwrap_definition(method_outer)
            method_name = _symbol_name(method_inner)
            qualified = f"{class_name}.{method_name}" if method_name else class_name
            results.extend(
                self._chunk_function(
                    repo, commit, path, language, lines, method_outer, method_inner, qualified, "method"
                )
            )
        return results

    def _chunk_function(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        lines: list[str],
        outer_node: Node,
        func_node: Node,
        symbol: str | None,
        kind: str,
    ) -> list[CodeChunk]:
        """Emit a single function/method chunk, splitting oversized bodies by block."""
        start_line, end_line = _node_line_range(outer_node)
        full_text = "\n".join(lines[start_line - 1 : end_line])
        if len(full_text) <= self.max_chunk_chars:
            return [
                self._make_chunk(
                    repo, commit, path, language, symbol, kind, start_line, end_line, full_text
                )
            ]

        body = func_node.child_by_field_name("body")
        if body is None or not body.named_children:
            return self._split_by_lines(
                repo, commit, path, language, lines, symbol, kind, start_line, end_line, ""
            )

        sig_end = body.start_point[0]  # 0-based row -> line before body's first line
        if sig_end < start_line:
            sig_end = start_line
        signature_header = "\n".join(lines[start_line - 1 : sig_end])

        # Group top-level statements inside the function body into sized blocks.
        blocks: list[tuple[int, int]] = []
        cur_start: int | None = None
        cur_end = sig_end
        cur_size = len(signature_header)

        for stmt in body.named_children:
            s_start, s_end = _node_line_range(stmt)
            stmt_text = "\n".join(lines[s_start - 1 : s_end])
            if cur_start is None:
                cur_start = s_start
                cur_end = s_end
                cur_size = len(signature_header) + len(stmt_text) + 1
            elif cur_size + len(stmt_text) + 1 <= self.max_chunk_chars:
                cur_end = s_end
                cur_size += len(stmt_text) + 1
            else:
                blocks.append((cur_start, cur_end))
                cur_start = s_start
                cur_end = s_end
                cur_size = len(signature_header) + len(stmt_text) + 1

        if cur_start is not None:
            blocks.append((cur_start, cur_end))

        results: list[CodeChunk] = []
        for idx, (b_start, b_end) in enumerate(blocks):
            body_text = "\n".join(lines[b_start - 1 : b_end])
            if len(signature_header) + len(body_text) + 1 > self.max_chunk_chars and b_end > b_start:
                results.extend(
                    self._split_by_lines(
                        repo,
                        commit,
                        path,
                        language,
                        lines,
                        symbol,
                        kind,
                        b_start,
                        b_end,
                        signature_header,
                    )
                )
                continue
            text = (
                f"{signature_header}\n    # ... (part {idx + 1})\n{body_text}"
                if idx > 0
                else f"{signature_header}\n{body_text}"
            )
            c_start = start_line if idx == 0 else b_start
            results.append(
                self._make_chunk(
                    repo, commit, path, language, symbol, kind, c_start, b_end, text
                )
            )
        return results

    def _split_by_lines(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        lines: list[str],
        symbol: str | None,
        kind: str,
        start_line: int,
        end_line: int,
        signature_header: str,
    ) -> list[CodeChunk]:
        """Fallback line splitter for a single huge block."""
        results: list[CodeChunk] = []
        budget = max(200, self.max_chunk_chars - len(signature_header) - 40)
        cur_start = start_line
        cur_len = 0
        for ln in range(start_line, end_line + 1):
            line_len = len(lines[ln - 1]) + 1
            if ln > cur_start and cur_len + line_len > budget:
                body_text = "\n".join(lines[cur_start - 1 : ln - 1])
                text = f"{signature_header}\n{body_text}" if signature_header else body_text
                results.append(
                    self._make_chunk(
                        repo, commit, path, language, symbol, kind, cur_start, ln - 1, text
                    )
                )
                cur_start = ln
                cur_len = line_len
            else:
                cur_len += line_len

        body_text = "\n".join(lines[cur_start - 1 : end_line])
        text = f"{signature_header}\n{body_text}" if signature_header else body_text
        results.append(
            self._make_chunk(
                repo, commit, path, language, symbol, kind, cur_start, end_line, text
            )
        )
        return results

    def _make_chunk(
        self,
        repo: str,
        commit: str,
        path: str,
        language: str,
        symbol: str | None,
        kind: str,
        start_line: int,
        end_line: int,
        text: str,
    ) -> CodeChunk:
        return CodeChunk(
            chunk_id=make_chunk_id(repo, commit, path, start_line, end_line),
            repo=repo,
            commit=commit,
            path=path,
            language=language,
            symbol=symbol,
            kind=kind,
            start_line=start_line,
            end_line=end_line,
            text=text,
            embed_text=build_embed_text(path, symbol, kind, text),
        )
