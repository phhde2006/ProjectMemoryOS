import { desk, change } from "./bridge";
import { Detail, Form, type Field, categories, relationships } from "./ui";
export { History } from "./history";

const memoryFields: Field[] = [
  ["category", "归在哪一类", categories, true],
  ["title", "标题"],
  ["content", "想记住的话", "area", true],
  ["tags", "标签，用逗号隔开", "tags"],
];
const personFields: Field[] = [
  ["name", "姓名", "text", true],
  ["nickname", "怎么称呼"],
  ["relationship_type", "关系", relationships],
  ["closeness", "亲密度 · 5 最近", "number", true],
  ["organization", "单位或学校"],
  ["role", "角色"],
  ["how_met", "怎么认识的"],
  ["birthday", "生日 · 月-日"],
  ["likes", "喜欢什么"],
  ["dislikes", "需要避开"],
  ["work_preferences", "合作偏好"],
  ["communication_style", "沟通习惯"],
  ["notes", "我想记住的", "area"],
];
const reason: Field = ["reason", "这次为什么改", "text", true];
export function Compose({ kind }) {
  const mem = ["memory", "goal"].includes(kind);
  return (
    <Detail>
      <small>写入本机</small>
      <h2>{mem ? "记一笔" : "新建名片"}</h2>
      {mem && <p>先存成待核实的记录，随时可以在记忆页逐条核实。</p>}
      <Form
        fields={mem ? memoryFields : [...personFields, ["contact_info", "联系方式"]]}
        initial={
          mem
            ? { category: kind === "goal" ? "goals" : "experiences" }
            : { closeness: 3, relationship_type: "friend" }
        }
        onSave={(b, key) =>
          change(
            mem ? "add_memory" : "add_person",
            b,
            {},
            undefined,
            undefined,
            key,
          )
        }
        afterSave={(r) => desk().go(mem ? "memory" : kind, r.id)}
      />
    </Detail>
  );
}
