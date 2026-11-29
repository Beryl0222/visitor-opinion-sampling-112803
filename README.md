# 文旅意见研究：归档与访谈选样

业务资料由各方以本地交换文件提交。资料中的组织、人名和事件为合成内容。
Python 3.11 可直接读取，仅使用标准库。

## 文本交换

`materials/desk.jsonl` 使用 UTF-8，每行是一条记录。`id` 是本套资料中的唯一编号，
`kind` 与 `body` 保留提供者的类别与正文，`refs` 是提供者给出的关联编号，未必已经
确认含义或归属，`attrs` 是随正文交来的元数据。输入顺序不代表生效或发生顺序。

意见中的作者显示名由投稿人填写。`trip` 是访客提供时保留的经历编号，`visit` 标明
访问场景。转载申报来自简报编辑，引用源可能多于一个。访谈回执/记录仅标识真实办理
过程，和一次独立旅游经历是不同概念。

## 领域口径

### 观点（Claim）

* 每条意见先切到最小分句：转折前后各自成观点，**“第一站等久了、第二站预约很顺”
  不会被合成一条总体情绪贴给两个站点**；每个分句只绑定它真正谈论的站点。
* 分句保留原句文本与字符位置，定位坐标形如 `U01#分句2`，运营方报告中的每条观点
  都可回溯到交换文件原话。
* 证据身份分四类分流：
  - `原作者切身体验`：可计入独立经历的改进证据；
  - `同伴转述`：尚待核实，不充当独立证据（如“听木杭说早场要等”）；
  - `未成行计划`：计划没有发生（如“想试预约船，后来没成行”），且“没成行”
    只作用于所在分句，不连累同句的亲历描述；
  - `运营方声明`：营销号/宣传材料自述，与访客证据分列。
* 站点别名（湖口 / Windrest Lake）统一归到规范站点编号；体验事项归并为
  排队、无障碍、预约、讲解等主题，并保留早场、夜场、下雨后等条件。

### 独立经历与重复识别

* **独立观测以“经历”去重，不以意见条数计数。** 同一 `trip` 的补报意见自动并入
  同一经历；双语稿、显示名同一人等待核关系需研究员确认后才合并。
* 经历澄清（如 C01）会生成“同一人”“同一经历”核对项；确认后独立经历数与各主题
  的可用证据同时重算。确认同一人时，其名下中英文稿的翻译关系级联确认。
* 转载申报只做**片段级**匹配：按被引作者的文字窗口定位实际复用的分句；编辑标题
  若超出源意见支持范围（如把沙洲厅“没排队”写成“两地均排队”），标记为
  不被支持的编辑断言。
* 两个发帖人共用同一段活动文案（含另一站点传单沿用宣传标题）只形成**文案级**
  分组，**不能据此认定同一访客或同一经历**。

### 访谈选样

* 名额按独立经历去重：同一经历的多条意见可用于同一次访谈，只占一个配额。
* 覆盖按实际证实的主题与场景计；访谈记录可核实同一经历包含多个目标主题。
* 双阶段选样：先补未覆盖的目标场景最低要求（周末 / 非周末），剩余名额再按
  主题优先序（无障碍 → 预约 → 排队 → 讲解）与缺证程度、同意联络时间排序。
  两者无法兼得时先保低覆盖场景，覆不满的范围单列缺口，不用另一类游客凑达标。
* 已完成/已确认的访谈锁定：不重发邀请，也不会被后来的相似意见自动替换；
  撤回的预约释放名额并暴露场景缺口。两次访谈事后发现属同一经历时，观察口径
  修正为一个经历，但 F11、F12 两次真实办理事实都保留。
* 尚未发出的邀请可随新资料重新改选；未同意联络的经历不进入候选池。

## 命令

```sh
# 读档（原有能力）
python3 records.py materials/desk.jsonl
python3 records.py materials/desk.jsonl --record R01

# 归档与选样（建议用隔离模式运行，资料路径作为参数传入）
python3 -I archiver.py materials/desk.jsonl overview
python3 -I archiver.py materials/desk.jsonl claims --station S01
python3 -I archiver.py materials/desk.jsonl duplicates
python3 -I archiver.py materials/desk.jsonl review
python3 -I archiver.py materials/desk.jsonl review --apply-clarifications --state state/review.json
python3 -I archiver.py materials/desk.jsonl decide RV-001 --confirm --state state/review.json
python3 -I archiver.py materials/desk.jsonl decide RV-002 --reject  --state state/review.json
python3 -I archiver.py materials/desk.jsonl sample   --state state/review.json
python3 -I archiver.py materials/desk.jsonl coverage --state state/review.json
python3 -I archiver.py materials/desk.jsonl report   --state state/review.json
```

`--state` 可放在子命令前后。核对决定写入本地 JSON 状态文件，下次运行时重放，
修正一处关系后独立观测数与主题证据随即变化。

## 代码结构

```
records.py            交换文件读档与字面校验（原有）
archiver.py           命令行入口（隔离模式下显式登记仓库路径）
archive/
  models.py           观点、核对项、访谈、选样口径等数据模型
  extraction.py       分句、站点/事项/条件绑定、证据身份与情绪
  graph.py            并查集经历归并、翻译/澄清核对、转载与文案分组
  review.py           核对状态持久化、转载编辑断言核查、片段重复报告
  sampling.py         选样口径解析、双阶段选样、访谈事实与核实主题
  reports.py          运营方改进说明、研究员联络清单、覆盖口径
  project.py / cli.py 装配门面与命令行
tests/                49 个 unittest 用例（含 desk.jsonl 端到端口径）
```

## 测试

```sh
python3 -I -m unittest discover -s tests -t . -v
```
