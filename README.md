# HAI-Agent · 基于工具调用与可验证反馈的计算机课程智能学习助手

支持 FIFO / LRU 页面置换、FCFS / SJF 非抢占式 CPU 调度。输入算法、访问序列和你的推演，查看每一步的物理页框、淘汰顺序，以及首次能证实的分歧。切换 FIFO / LRU 就可以检验自己的猜想。

![示例纠错与工具回放，离线模式](docs/demo.png)

## 检索、跨会话记忆和错题复习

[真实评测报告及逐题数据](evals/deepseek/README.md) · [离线汇总脚本](summarize.py)

- 打开“课程库”检索自编 Markdown 笔记。每段包含文件名、原文行号、内容标识。DeepSeek 概念问答用召回片段生成带引用回答，引用 ID 不合规则显示原文。验证 ID 不能保证解释逐句正确。数值结论由模拟器计算。
- 向 notes 目录添加 Markdown 文件，每节使用一级标题，重启服务重建索引。段落较长时按 450 字、50 字重叠切片。默认中文双字词和英文词 BM25，混合模式增加本地 BGE-M3 归一化向量内积，通过 RRF 融合排名并优先匹配显式术语。按需加载模型，小型语料在内存做精确搜索。
- 点击“示例纠错”，打开“错题本”，在新会话中问“出题考我”。系统优先选待复习记录中累计错误较多的页面置换规则。点击某条错题的“练一道变式题”可定向复习，通过后改变该条状态。普通练习只计入总体成绩，不将其他错题自动标为通过。
- 复习仅针对 FIFO/LRU。SQLite 按浏览器持久 Cookie 分组，记录练习次数、正确次数、错误轨迹和复习结果。跨会话只注入统计与优先规则。更换浏览器或清除 Cookie 会失去原档案入口。可移除单条或清空整个档案及对话。此标识用于本地演示，不能替代多用户登录。旧版无归属的会话不会自动分配到新档案。

![错题本](docs/memory.png)

### 混合模式

默认安装不下载大模型。已有 BGE-M3 缓存的环境可直接设置 HAI_DENSE=1。第一次使用需在所选 Python 环境安装可选依赖并单独准备模型。下载前预留数 GB 空间。

~~~powershell
.\.venv\Scripts\python -m pip install -r requirements-dense.txt
.\.venv\Scripts\python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-m3', device='cpu')"
.\start.ps1 -Dense -DeepSeek
~~~

如果使用已经安装依赖和缓存模型的其他环境，可以用 -PythonPath 指定解释器，该模式不会安装或更改已有依赖。混合模式仅从本地加载模型，缓存缺失时先准备模型或改用默认 BM25。Docker 默认是轻量版。

## CPU 调度与工具调用

输入「比较 FCFS 和 SJF，进程为 P1(0,6) P2(1,4) P3(2,1)」。括号内依次是到达时刻和运行时间。点击 CPU 调度按钮可以直接试用。图中标注起止时间，短任务为便于阅读有最小宽度。

![两种调度策略的时间线与等待时间](docs/cpu.png)

[scheduling.py](scheduling.py) 只在 CPU 空闲时选择已经到达的进程。平局按到达时间、输入顺序处理。允许最多 32 个进程，输入带名称与非负整数到达时间，运行时间需为正整数。支持用「改用 SJF」沿用上轮进程。

## DeepSeek 模式

Windows PowerShell 在项目根目录运行以下命令，按隐藏提示输入密钥。不要把密钥贴到网页聊天框、源代码或命令参数中。

~~~powershell
.\start.ps1 -DeepSeek
~~~

也可以在启动进程前设置 DEEPSEEK_API_KEY。它优先于通用配置，固定请求 https://api.deepseek.com 的兼容接口。默认 deepseek-flash，关闭思考模式，可用 DEEPSEEK_MODEL 指定兼容型号。参考 [DeepSeek 接口文档](https://api-docs.deepseek.com/)。每轮最多 3 次模型请求，工具入参校验失败允许修正一次。首轮连接失败不写记录，已经取得工具结果后若后续网络失败会标明中断。界面记录实际工具参数、执行耗时及成功返回的 token 统计，不保存认证信息。

## 本地运行

使用 Python 3.13。在 Windows PowerShell 进入项目目录，首次安装需要联网。可直接运行 .\start.ps1 或按以下步骤手动启动。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m unittest -v
.\.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000
~~~

浏览器打开 [本地工作台](http://127.0.0.1:8000)。Linux 与 macOS 请使用 .venv/bin/python。Docker 备选命令为 docker build -t hai-agent . 和 docker run --rm -p 127.0.0.1:8000:8000 hai-agent，容器删除后其中的数据不保留。

| 运行模式 | 启用方式 | 能力边界 |
| --- | --- | --- |
| 离线规则 | 默认，无需密钥 | 识别示例句式和关键参数，运行本地算法与核对工具。没有语言模型推理。 |
| DeepSeek | 运行启动脚本加 -DeepSeek | 默认 deepseek-flash，按用量收费 |
| 通用模型工具调用 | 启动前同时配置 HAI_MODEL、HAI_API_KEY，可选 HAI_BASE_URL | 兼容 Chat Completions 的模型串行选择工具，模型需要支持 tools。默认服务地址为 https://api.openai.com/v1。仅向模型发送当前问题、结构化题目状态和本轮工具反馈。 |

密钥只通过进程环境注入，无需在网页填写。模型模式会向所配置的提供商发送上述数据，可能产生费用。请使用公开练习材料。无登录的单用户本地演示，使用单个服务进程，不要直接暴露到互联网。SQLite 默认写入 hai.db，可通过 HAI_DB 改路径。浏览器只记录当前会话编号，点击新会话不会删除先前记录。

## 试一遍

逐条发送以下消息，或点击首页示例。

1. 「FIFO，访问 1 2 1 3，最后淘汰了 2。」先补页框数。
2. 「两个空框，前三步缺页、缺页、命中。」第 4 步应淘汰 1，点击任意一列回看队列变化。
3. 「那换成 LRU 呢？」相同序列，最后淘汰 2。两者缺页次数都为 3。
4. 「讲义依据在哪？」展开课程依据。
5. 「考我」出一题，刷新页面，直接回复一个数字完成批改。

边界例子：新会话输入「FIFO，2 个空框，访问 1 2 1 3，我算出 4 次缺页，第一处错在哪？」只能核对总数，不能推断首错。提交前缀时只检查给出的命中与缺页，以及显式给出的最终淘汰页。

## 设计

~~~text
浏览器 → FastAPI → SQLite 恢复任务 → LangGraph 决策 → 校验工具参数
                                          ↑            ↓
                                      继续或结束 ← 执行工具
                                          ↓
                          工具事实与讲义 → 事务提交 → 页面逐步回放
~~~

- [agent.py](agent.py) 负责两种选路模式、工具调用 ID 与结果回传。每轮最多执行 3 个串行调用，重复调用停止。缺参和出题后等待下一条消息。保留可验证的工具输出，不展示模型自由生成的计算结果。
- [tools_os.py](tools_os.py) 定义六个模型可见工具。模拟内部按需执行 check_steps。只有收到学生作答才记录成绩，变式题优先考查最近错过的规则。
- [paging.py](paging.py) 用队列维护淘汰顺序，物理槽位另存。仅支持初始空内存、1–16 个框、至多 100 次访问、页号 0–9999。提供小范围反例搜索供开发验证。
- [app.py](app.py) 以 thread_id 隔离任务，request_id 对重试去重。单进程内按会话分桶加锁，任务状态和本次回放一同提交。接口说明见 [本地 API 文档](http://127.0.0.1:8000/docs)。
- [notes/os.md](notes/os.md) 与 [扩展讲义](notes/systems.md) 合计 24 个自编知识点。只读本地课程目录，当前不开放网页上传。

## 如何核验

运行 python -m unittest -v。[工具测试](test_paging.py) 用独立时间戳算法对照 6,552 组小输入的缺页、淘汰和驻留集合。这个数字只衡量程序覆盖范围。[应用测试](test_agent.py) 包含 [三个开发案例](evals/dev_examples.jsonl)、重复提交、异常、工具回传和离线对照。模型调用使用模拟响应。这些测试不需要密钥。

### 实测记录与复现

使用 [live_check.py](live_check.py) 执行 python live_check.py，按隐藏提示输入密钥。该命令会发起付费请求。一次 deepseek-flash 冒烟测试结果如下。三个用例连续运行，共 6 次模型请求。延迟包含网络及工具调用，单轮结果不代表平均性能。

| 用例 | 核验结果 | 输入 / 输出 tokens | 延迟 |
|---|---|---:|---:|
| FIFO 错步定位 | 第 4 步，淘汰 1 | 3200 / 126 | 2752 ms |
| 继承题目切换 LRU | 淘汰 2 | 3167 / 42 | 2617 ms |
| FCFS / SJF 对比 | 平均等待 4.33 / 3.33 | 3280 / 118 | 2835 ms |

运行 python evaluate.py 默认完全离线。80 个合成回归任务由 12 个概念检索、16 个计算、16 个逐步纠错、12 个跨轮修改、12 个缺参和 12 个练习任务构成。用时间戳参考算法生成计算标签。概念只核对标题，练习只核对等待和计分，未人工评估解释质量。可用 --export 导出任务模板，练习题内容运行时随机生成。只有显式加 --deepseek --limit 3 且提供环境变量才会发送该批次的前 3 个任务，按实际调用计费。此任务集用于开发回归，没有盲测或学习效果结论。

## 项目来源

本分支在团队项目 [xu-wen-yu/HAI](https://github.com/xu-wen-yu/HAI) 的 [原始版本](https://github.com/ESU00509/HAILaw/tree/cc19b18b9f55fab8bd090b38c3e7ddc9f54037fb) 上重构。原版为 Flask 课程问答与知识库系统。本分支借助 Codex 重新实现了工具、编排、会话、工作台和测试，移除了旧上传示例与运行时索引。原版历史保留，见 [MIT 许可证](LICENSE)。
