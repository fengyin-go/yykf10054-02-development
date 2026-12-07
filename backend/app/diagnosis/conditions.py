"""诊断规则条件解析器。

规则条件是一段可读的小表达式，只做文本包含匹配，不使用 ``eval`` 等动态执行：

- 裸关键词：``振动异常`` —— 故障描述中包含该词即命中；
- 显式包含：``包含(振动异常)``、``包含：绝缘``、``contains(绝缘)``；
- 否定：``不包含(绝缘)``、``不含振动``、``!振动``；
- 组合：``振动异常 且 绝缘``、``振动异常 AND 绝缘``、
  ``振动异常 或 绝缘``、``(振动 且 异响) 或 温度``。

结构写错（括号不配对、空关键词、悬空运算符等）会抛
:class:`ConditionParseError`，调用方据此把规则排除在分类之外。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

__all__ = [
    "ConditionParseError",
    "KeywordNode",
    "AndNode",
    "OrNode",
    "parse_condition",
    "evaluate_condition",
    "inspect_condition",
    "collect_keywords",
    "normalize_keyword",
    "keyword_matches",
]


class ConditionParseError(ValueError):
    """规则条件无法解析为合法的匹配表达式。"""


@dataclass(frozen=True)
class KeywordNode:
    keyword: str
    negate: bool = False


@dataclass(frozen=True)
class AndNode:
    left: Any
    right: Any


@dataclass(frozen=True)
class OrNode:
    left: Any
    right: Any


_NODE = KeywordNode | AndNode | OrNode

# 中文运算符按长度优先排列，避免「包含」被「含」之类的短词抢先。
_CN_OPERATORS = (
    "不包含", "不含有", "不含", "包含", "含有",
    "并且", "而且", "或者", "或是", "以及",
    "或", "与", "和", "且",
)
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9_./+\-]+")
_QUOTE_PAIRS = {'"': '"', "'": "'", "“": "”", "‘": "’"}

_AND_CN = {"且", "并且", "而且", "与", "和", "以及"}
_OR_CN = {"或", "或者", "或是"}
_CONTAIN_CN = {"包含", "含有", "contains", "include", "has"}
_NOT_CONTAIN_CN = {"不包含", "不含有", "不含"}

# 裸关键词常带的叙述性前后缀，匹配时做一次宽容归一（只在直接包含失败后启用）。
_LEAD_FILLER_RE = re.compile(
    r"^(?:当|若|如果|假如)?"
    r"(?:设备|装置|电机|电动机|机组|泵|风机|变压器|齿轮箱|压缩机|轴承)?"
    r"(?:出现了?|发生了?|存在|检测到|监测到|探测到|发现|显示|提示|表明|反映|伴有|伴随|有)"
    r"+"
)
_TRAIL_FILLER_RE = re.compile(r"(?:的时候|时的情况|的情况|的情形|的现象|现象|时)$")
_EDGE_PUNCT_RE = re.compile(r"^[\s：:，,。.;；、()（）\[\]【】\"'“”‘’]+|[\s：:，,。.;；、()（）\[\]【】\"'“”‘’]+$")


def normalize_keyword(raw: str) -> str:
    """去掉引号与关键词首尾的标点空白。"""
    keyword = str(raw or "").strip()
    keyword = keyword.strip("\"'“”‘’")
    return _EDGE_PUNCT_RE.sub("", keyword).strip()


def _core_keyword(keyword: str) -> str:
    """把 ``出现振动异常`` 这类叙述性关键词收敛为核心词 ``振动异常``。"""
    core = _LEAD_FILLER_RE.sub("", keyword)
    core = _TRAIL_FILLER_RE.sub("", core)
    return core.strip()


def keyword_matches(keyword: str, symptom: str) -> tuple[bool, list[str]]:
    """判断单个关键词是否出现在故障描述中。

    返回 ``(是否命中, 实际命中的词形列表)``。先做直接子串匹配；
    失败时再尝试剥离叙述性前后缀后的核心词。
    """
    keyword = normalize_keyword(keyword)
    if not keyword:
        return False, []
    if keyword in symptom:
        return True, [keyword]
    core = _core_keyword(keyword)
    if core and core != keyword and core in symptom:
        return True, [keyword, core]
    return False, []


@dataclass
class _Token:
    kind: str
    value: str
    pos: int


def _match_cn_operator(text: str, pos: int) -> str | None:
    for operator in _CN_OPERATORS:  # 元组已按长度优先排序
        if text.startswith(operator, pos):
            return operator
    return None


def _tokenize(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    pos = 0
    length = len(text)
    while pos < length:
        char = text[pos]
        if char.isspace():
            pos += 1
            continue
        if char == "(":
            tokens.append(_Token("lparen", char, pos))
            pos += 1
            continue
        if char == ")":
            tokens.append(_Token("rparen", char, pos))
            pos += 1
            continue
        if char == "!":
            tokens.append(_Token("bang", char, pos))
            pos += 1
            continue
        if text.startswith("&&", pos) or text.startswith("||", pos):
            tokens.append(_Token("op", text[pos:pos + 2], pos))
            pos += 2
            continue
        if char in _QUOTE_PAIRS:
            closing = _QUOTE_PAIRS[char]
            end = text.find(closing, pos + 1)
            if end == -1:
                raise ConditionParseError(f"第 {pos + 1} 个字符附近的引号没有闭合")
            tokens.append(_Token("quote", text[pos:end + 1], pos))
            pos = end + 1
            continue
        ascii_match = _ASCII_WORD_RE.match(text, pos)
        if ascii_match:
            tokens.append(_Token("word", ascii_match.group(), pos))
            pos = ascii_match.end()
            continue
        cn_op = _match_cn_operator(text, pos)
        if cn_op is not None:
            tokens.append(_Token("cn", cn_op, pos))
            pos += len(cn_op)
            continue
        # 其余中文字符按一个文本段累积，遇到空白、括号、ASCII 词或中文运算符即止。
        end = pos + 1
        while end < length:
            nxt = text[end]
            if nxt.isspace() or nxt in "()&|!\"'“”‘’":
                break
            if _ASCII_WORD_RE.match(text, end):
                break
            if _match_cn_operator(text, end) is not None:
                break
            end += 1
        tokens.append(_Token("text", text[pos:end], pos))
        pos = end
    return tokens


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.tokens = _tokenize(text)
        self.index = 0

    def peek(self) -> _Token | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def advance(self) -> _Token:
        token = self.peek()
        if token is None:
            raise ConditionParseError("条件不完整：缺少关键词或右括号")
        self.index += 1
        return token

    def parse(self) -> _Node:
        if not self.tokens:
            raise ConditionParseError("条件为空")
        node = self.parse_or()
        if self.index != len(self.tokens):
            leftover = self.tokens[self.index]
            raise ConditionParseError(f"条件存在无法解析的多余内容：{leftover.value!r}")
        return node

    def parse_or(self) -> _Node:
        node = self.parse_and()
        while True:
            token = self.peek()
            if token is None:
                break
            is_or = (
                (token.kind == "op" and token.value == "||")
                or (token.kind == "word" and token.value.upper() == "OR")
                or (token.kind == "cn" and token.value in _OR_CN)
            )
            if not is_or:
                break
            self.advance()
            right = self.parse_and()
            node = OrNode(node, right)
        return node

    def parse_and(self) -> _Node:
        node = self.parse_unary()
        while True:
            token = self.peek()
            if token is None:
                break
            is_and_op = (
                (token.kind == "op" and token.value == "&&")
                or (token.kind == "word" and token.value.upper() == "AND")
                or (token.kind == "cn" and token.value in _AND_CN)
            )
            if is_and_op:
                self.advance()
                right = self.parse_unary()
                node = AndNode(node, right)
                continue
            # 两个关键词原子相邻（如「振动异常 绝缘」）按“同时满足”处理。
            if self._starts_primary(token):
                right = self.parse_unary()
                node = AndNode(node, right)
                continue
            break
        return node

    @staticmethod
    def _starts_primary(token: _Token) -> bool:
        if token.kind in {"lparen", "bang", "quote", "word", "text"}:
            return True
        if token.kind == "cn" and token.value in (_CONTAIN_CN | _NOT_CONTAIN_CN):
            return True
        return False

    def parse_unary(self) -> _Node:
        token = self.peek()
        if token is None:
            raise ConditionParseError("条件在运算符后缺少关键词")
        if token.kind == "bang":
            self.advance()
            keyword = self._parse_keyword_atom()
            return KeywordNode(keyword=keyword, negate=True)
        if token.kind == "cn" and token.value in _NOT_CONTAIN_CN:
            self.advance()
            keyword = self._parse_keyword_atom()
            return KeywordNode(keyword=keyword, negate=True)
        return self.parse_primary()

    def parse_primary(self) -> _Node:
        token = self.peek()
        if token is None:
            raise ConditionParseError("条件不完整：缺少关键词")
        if token.kind == "lparen":
            self.advance()
            node = self.parse_or()
            closing = self.peek()
            if closing is None or closing.kind != "rparen":
                raise ConditionParseError("括号不配对：缺少右括号「)」")
            self.advance()
            return node
        if token.kind == "cn" and token.value in _CONTAIN_CN:
            self.advance()
            keyword = self._parse_keyword_atom()
            return KeywordNode(keyword=keyword, negate=False)
        if token.kind == "word" and token.value.lower() in {"contains", "include", "has"}:
            self.advance()
            keyword = self._parse_keyword_atom()
            return KeywordNode(keyword=keyword, negate=False)
        if token.kind in {"quote", "word", "text"}:
            self.advance()
            keyword = normalize_keyword(token.value)
            if not keyword:
                raise ConditionParseError("关键词为空")
            return KeywordNode(keyword=keyword, negate=False)
        raise ConditionParseError(f"无法解析的条件片段：{token.value!r}")

    def _parse_keyword_atom(self) -> str:
        """``包含`` 后面的关键词：支持 ``包含(词)`` 与 ``包含 词``。"""
        token = self.peek()
        if token is None:
            raise ConditionParseError("「包含」后缺少关键词")
        if token.kind == "lparen":
            self.advance()
            keyword_token = self.peek()
            if keyword_token is None or keyword_token.kind not in {"quote", "word", "text"}:
                raise ConditionParseError("括号内缺少关键词")
            self.advance()
            closing = self.peek()
            if closing is None or closing.kind != "rparen":
                raise ConditionParseError("括号不配对：缺少右括号「)」")
            self.advance()
            keyword = normalize_keyword(keyword_token.value)
        elif token.kind in {"quote", "word", "text"}:
            self.advance()
            keyword = normalize_keyword(token.value)
        else:
            raise ConditionParseError(f"「包含」后应为关键词，却遇到 {token.value!r}")
        if not keyword:
            raise ConditionParseError("关键词为空")
        return keyword


def parse_condition(text: str) -> _Node:
    """把条件字符串解析为 AST；非法时抛 :class:`ConditionParseError`。"""
    if text is None or not str(text).strip():
        raise ConditionParseError("规则条件为空")
    return _Parser(str(text)).parse()


def collect_keywords(node: _Node) -> list[str]:
    """收集 AST 中出现的全部关键词（去重保序），用于界面展示。"""
    found: list[str] = []

    def walk(current: _Node) -> None:
        if isinstance(current, KeywordNode):
            if current.keyword not in found:
                found.append(current.keyword)
        else:
            walk(current.left)
            walk(current.right)

    walk(node)
    return found


def evaluate_condition(node: _Node, symptom: str) -> tuple[bool, list[str]]:
    """在故障描述上求值 AST，返回 ``(是否命中, 命中的词形)``。"""
    hits: list[str] = []

    def eval_node(current: _Node) -> bool:
        if isinstance(current, KeywordNode):
            matched, terms = keyword_matches(current.keyword, symptom)
            if current.negate:
                return not matched
            if matched:
                for term in terms:
                    if term not in hits:
                        hits.append(term)
            return matched
        if isinstance(current, AndNode):
            return eval_node(current.left) and eval_node(current.right)
        return eval_node(current.left) or eval_node(current.right)

    return eval_node(node), hits


def inspect_condition(text: Any) -> dict[str, Any]:
    """供列表/界面使用的条件体检结果，永不抛异常。"""
    raw = "" if text is None else str(text)
    try:
        ast = parse_condition(raw)
        return {
            "valid": True,
            "error": None,
            "keywords": collect_keywords(ast),
        }
    except ConditionParseError as exc:
        return {"valid": False, "error": str(exc), "keywords": []}
