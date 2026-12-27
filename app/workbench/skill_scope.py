"""从技能快照判定可部署的宿主。绝不执行正文，也不以来源路径或技能名称推测。"""

import re
import unicodedata

import yaml

from app.workbench.assets import _HARNESSES
from app.workbench.skill_sources import SkillCandidate, _frontmatter, read_skill_document


_ALL = frozenset(_HARNESSES)
_ALIASES = {
    "codex": r"(?:openai[ _-]+)?codex(?:[ _-]+(?:cli|desktop))?",
    "claude_code": r"(?:anthropic[ _-]+)?claude[ _-]*code",
    "antigravity": r"(?:google[ _-]+)?anti[ _-]*gravity",
    # 单独辨认其他常见宿主，尤其不能根据名称相似而推断支持本机三端。
    "other": r"claude[ _-]+desktop|gemini[ _-]+cli|cursor|windsurf|open[ _-]?code|"
             r"(?:github[ _-]+)?copilot(?:[ _-]+cli)?|cline|aider|kiro|roo[ _-]+code|qwen[ _-]+code",
}
_TOOL = r"(?<![a-z0-9_])(?:" + "|".join(_ALIASES.values()) + r")(?![a-z0-9_])"
_SEP = r"\s*(?:,\s*(?:and |or )?|、|/|\||&|\+|\band\b|\bor\b|和|或|与|及)\s*"
_TOOLS = _TOOL + r"(?:" + _SEP + _TOOL + r")*"
_NAMES = re.compile(_TOOL)
_ONLY = re.compile(
    r"(?:\b(?:only (?:for|supports?|works (?:in|with|on)|runs? (?:in|on)|compatible with|available in)|"
    r"(?:works|runs|available|supported|compatible) only (?:in|on|with)|exclusive(?:ly)? (?:for|to)|"
    r"requires?|must (?:be )?(?:run|used) (?:in|on|with))\s+"
    r"|(?:仅|只|专门)(?:能|可)?(?:适用|适配|支持|兼容|面向|运行|用于|限|限于|供)?(?:于|在|用)?\s*"
    r"|(?:必须|需要|依赖)\s*(?:在|使用|运行于)?\s*)"
    r"(?P<prefix>" + _TOOLS + r")"
    r"|(?P<suffix>" + _TOOLS + r")[ \t-]*(?:专用|独占|限定|独有|only\b|exclusive\b|is required\b)"
)
_LABEL = re.compile(r"^(?:适用(?:环境|范围|工具|宿主|平台)|兼容(?:环境|平台)|"
                    r"supported (?:harnesses|agents)|compatibility|harness(?:es)?)\s*:\s*(.*)$")
_NEGATIVE = re.compile(r"不(?:仅|只|是|限|需要|依赖)|并非|无需|非专用|可选|如果|若在|"
                       r"\b(?:not|isn't|optional|if available|if using|if you use|when using)\b")
_EXAMPLE = re.compile(r"^(?:使用示例|用法示例|示例|例子|例如|参考|举例|examples?\b|"
                      r"usage examples?\b|references?\b|for example\b|e\.g\.)")
_REFERENCE = re.compile(r"文档中|用法示例|对比|比较|如何编写|介绍|例如|举例|安装示例|"
                        r"\b(?:example|reference|for instance|documentation for|guide to|compare)\b")
_COMPATIBLE = re.compile(r"^(?:compatible with|supports?|runs (?:in|on)|works (?:in|with)|"
                         r"适用(?:于)?|支持|兼容)\s*" + _TOOLS)
_SCOPE_KEYS = {
    "harness", "harnesses", "supported-harnesses", "allowed-harnesses", "target-harness",
    "target-harnesses", "supported-agents", "target-agents", "compatible-harnesses", "skill-scope",
    "supported-harness", "required-harness", "required-harnesses", "harness-scope",
}
_HINT_KEYS = {"scope", "agents", "agent", "targets", "target", "platform", "platforms",
              "supported-platforms", "compatible-with", "compatibility", "supported-tools"}
_UNIVERSAL = {"*", "all", "universal", "portable", "通用", "全部", "所有工具", "全平台"}
_MECHANISMS = {
    "claude_code": re.compile(r"\$\{?claude_(?:skill_dir|plugin_root|plugin_data|session_id)\b|"
                              r"\b(?:askuserquestion|enterplanmode|exitplanmode)\b"),
    "codex": re.compile(r"\b(?:mcp__codex_app__\w+|functions\.exec|multi_tool_use\.parallel|"
                         r"collaboration\.spawn_agent)\b"),
    "antigravity": re.compile(r"\b(?:task_boundary|browser_subagent|notify_user)\b"),
}
_REQUIRED = re.compile(r"^(?:use|invoke|call|run|execute)\b|\b(?:must|requires?|required|depends on)\b|"
                       r"必须|需要|依赖|调用|执行")


def _normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _keys(text):
    names = _NAMES.findall(text)
    return frozenset(key for key in _HARNESSES if any(re.fullmatch(_ALIASES[key], n) for n in names))


def _values(node):
    if isinstance(node, yaml.ScalarNode):
        return [node.value]
    if isinstance(node, yaml.SequenceNode) and all(isinstance(n, yaml.ScalarNode) for n in node.value):
        return [n.value for n in node.value]
    return []


def _prose(body):
    # 排除示例章节、引用、代码块及安装位置，避免将示范的第三方技能判为本技能依赖。
    fence, example = None, 0
    for raw in body.splitlines():
        line = _normalize(raw)
        if line.startswith(("```", "~~~")):
            if not fence or line[0] == fence:
                fence = None if fence else line[0]
            continue
        if fence or line.startswith(">") or raw.startswith(("    ", "\t")):
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)", line)
        if heading:
            level = len(heading[1])
            if example and level <= example:
                example = 0
            if _EXAMPLE.match(heading[2]):
                example = example or level
            line = heading[2]
        line = line.lstrip("-* ").replace("**", "").replace("`", "")
        if not example and not _EXAMPLE.match(line) and line:
            yield line


def _declarations(fields, body):
    records = list(fields.items())
    metadata = fields.get("metadata")
    if isinstance(metadata, yaml.MappingNode):
        records.extend((k.value, v) for k, v in metadata.value if isinstance(k, yaml.ScalarNode))
    for field, node in records:
        key = _normalize(field).replace("_", "-")
        values = _values(node)
        text = _normalize(", ".join(values))
        if key in _SCOPE_KEYS or key in _HINT_KEYS:
            if text in _UNIVERSAL:
                yield _ALL
            elif key in _SCOPE_KEYS or re.fullmatch(_TOOLS, text):
                yield _keys(text)
            elif key == "compatibility" and (_NAMES.match(text) or _COMPATIBLE.match(text)) \
                    and not (_NEGATIVE.search(text) or _REFERENCE.search(text)):
                yield _keys(text)
            elif key in {"scope", "compatibility", "compatible-with"}:
                yield from _sentences(text)
        elif key in ("allowed-tools", "required-tools"):
            yield from _mechanisms(text)
        elif key == "context" and text == "fork":
            yield frozenset({"claude_code"})
        elif key == "description":
            yield from _sentences(text)
    for line in _prose(body):
        # 长行分段并留重叠区，避免漏掉文末或跨边界的专用声明，限制单次正则匹配长度。
        for start in range(0, len(line), 2048):
            yield from _sentences(line[start:start + 2304])


def _mechanisms(line):
    for key, pattern in _MECHANISMS.items():
        if pattern.search(line):
            yield frozenset({key})


def _sentences(text):
    for sentence in re.split(r"[。!！?？;；]|\.\s+", text):
        sentence = sentence.strip()
        if not sentence or _NEGATIVE.search(sentence) or _EXAMPLE.match(sentence) or _REFERENCE.search(sentence):
            continue
        label = _LABEL.match(sentence)
        if label and re.fullmatch(_TOOLS, label[1]):
            yield _keys(label[1])
        for match in _ONLY.finditer(sentence):
            yield _keys(match["prefix"] or match["suffix"])
        if _REQUIRED.search(sentence):
            yield from _mechanisms(sentence)


def _blocked(reason):
    return dict(keys=(), locked=True, reason=reason)


def deployment_scope(skill: SkillCandidate, *, document: bytes | None = None) -> dict:
    """按固定顺序返回允许的目标。目标范围不代表该工具已经安装或登录。"""
    try:
        fields, body = _frontmatter(document if document is not None else read_skill_document(skill.directory))
        if any(not isinstance(fields.get(k), yaml.ScalarNode) for k in ("name", "description")):
            raise ValueError
        if fields["name"].value.strip().lower() != skill.name or not fields["description"].value.strip():
            raise ValueError
        scopes = set(_declarations(fields, body))
    except (OSError, ValueError):
        return _blocked("无法核对技能说明，请重新选择来源。")
    if len(scopes) > 1:
        return _blocked("技能声明的适用范围互相冲突，请核对 SKILL.md。")
    targets = scopes.pop() if scopes else _ALL
    if not targets:
        return _blocked("技能指定的运行环境不在当前支持范围内，无法部署。")
    keys = tuple(key for key in _HARNESSES if key in targets)
    if targets == _ALL:
        return dict(keys=keys, locked=False, reason="通用技能，默认部署到全部适用工具。")
    labels = "、".join(_HARNESSES[key] for key in keys)
    return dict(keys=keys, locked=True, reason=f"根据技能说明或必需的工具，仅可部署到 {labels}。")
