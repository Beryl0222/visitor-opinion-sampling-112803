# 文旅意见研究

业务资料由各方以本地交换文件提交。资料中的组织、人名和事件为合成内容。Python 3.11.2 可直接读取，使用标准库。

## 文本交换

`materials/desk.jsonl` 使用 UTF-8，每行是一条记录。`id` 是本套资料中的唯一编号，`kind` 与 `body` 保留提供者的类别与正文，`refs` 是提供者给出的关联编号，未必已经确认含义或归属。`attrs` 是随正文交来的元数据。输入顺序不代表生效或发生顺序。

意见中的作者显示名由投稿人填写。trip 是在访客提供时保留的经历编号，visit 标明访问场景。转载申报来自简报编辑，引用源可能多于一个。访谈记录 appointment 仅标识真实办理过程，和一次独立旅游经历是不同概念。

## 读档

```sh
python3 records.py materials/desk.jsonl
python3 records.py materials/desk.jsonl --record R01
python3 -m unittest discover -s tests -v
```

读档输出资料分布或指定记录的原内容。检查涵盖资料引用、编码保真及交换文件内的编号冲突。
