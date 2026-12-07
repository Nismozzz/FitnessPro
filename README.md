<div align="center">

# FitnessPro

**AI 私人教练与训练管理助手**

基于 LLM、RAG 与工具调用，将训练目标转化为可执行、可记录、可调整的训练计划。

[快速开始](#快速开始) · [配置说明](#配置说明) · [Docker 部署文档](deploy/README.md)

</div>

---

## 项目简介

FitnessPro 是面向健身人群的 AI 训练管理平台。用户可以通过对话描述目标、训练经验、时间安排和器械条件，系统结合用户档案、动作知识库与训练文献，辅助制定周计划、记录训练、查看统计，并根据实际表现提出下一周的调整建议。用户也可结合饮食偏好、习惯与限制，查询健身菜谱和营养信息。

- **智能问答**：查询动作步骤、目标肌群和训练原理，查看回答引用的知识库来源。
- **个性化计划**：结合目标、训练水平、伤病及可用器械生成周计划，并通过代码规则校验。
- **训练记录**：保存实际完成的组数、次数和负重，查看完成率、训练容量及个人表现。
- **渐进调整**：根据历史记录提出加重、减重或动作替换建议，确认后生成新版本计划。
- **营养与菜谱**：检索增肌餐、减脂餐等健身菜谱，查看食材、份量、热量和营养素，并结合训练安排提供饮食搭配建议。
- **器械识别**：上传器械照片，识别候选并确认，再查询适用的训练动作。
- **长期记忆**：从对话提取训练与饮食相关信息，支持确认、替换和归档。已确认的记忆用于后续对话。

适用于希望获得训练规划辅助、管理日常训练记录和持续追踪进展的用户。当前图片功能面向健身器械识别，不提供体态诊断或疾病判断。

## 技术亮点

- **知识库混合检索**：动作、文献和菜谱分别建立索引，使用 Qdrant 向量检索、BM25 与 RRF 融合。动作与文献检索支持 Reranker 重排序。
- **可追溯的回答引用**：为本轮可见证据分配编号，保存字段与片段快照，支持当前回答及历史消息中的来源查看。
- **Agent 工具编排**：通过工具调用完成检索、档案管理、计划草拟、训练记录与统计，前端可选择本轮允许使用的工具。
- **训练 Skill 渐进式披露**：常驻技能元信息，规划相关任务按需加载完整规则，覆盖训练分化、重量日、容量日与渐进超负荷。
- **规则校验与计划版本化**：用代码检查计划约束；调整建议经确认后保存为新版本，保留历史计划与训练记录。
- **独立视觉模型**：图片识别与文本对话分别配置模型，当前视觉模型使用 DeepSeek Flash 并复用快速模型密钥。
- **执行追踪与质量评估**：记录 LLM、检索与工具调用，提供运行监控、离线评测与可选的 RAGAS 在线评估。
- **请求限流与并发控制**：Redis 共享对话锁、请求计数和登录失败计数，发起对话前按用户检查 LLM Token 日预算。
- **容器化部署**：Docker Compose 编排前后端、PostgreSQL、Qdrant、Redis、数据库迁移与首次入库任务。

| 层级 | 技术 |
| --- | --- |
| 后端 | Python 3.12+、FastAPI、Pydantic 2 |
| 数据持久化 | SQLAlchemy 2 异步 ORM、Alembic、PostgreSQL / SQLite |
| 限流与并发 | Redis、redis.asyncio |
| 模型接入 | OpenAI 兼容接口，独立配置 fast / normal / vision |
| 知识检索 | Qdrant、BAAI/bge-m3、BM25、jieba、RRF、bge-reranker |
| 前端 | React 19、TypeScript、Vite 7、Recharts、react-markdown |
| 部署与测试 | Docker Compose、Nginx、pytest、Node.js Test Runner |

## 核心功能

### 1. Agent 智能训练助手

- 支持多轮对话、会话列表、历史消息回看与会话删除。
- 通过 SSE 流式输出回答，展示工具调用过程与结果。刷新页面或重新打开会话时，仍在运行的任务会重放已产生的事件，并继续推送后续输出。
- 每轮对话的请求、任务状态和最终回答保存到业务数据库。后端重启后，执行中的轮次标记为已中断，用户可在会话中对最新一轮点击「重试本轮」。
- Agent 在执行工具批次前、每个工具返回后和批次结束时保存断点，记录模型上下文、工具执行进度和引用证据。重试从最近的断点继续，模型流式输出中途被打断时会重新请求该次模型调用。已提交的业务写入可通过操作回执复用结果，避免重复写入。
- 输入区可选择 Fast / Normal 模型档位及本轮工具集。
- 执行面板可显示或隐藏模型阶段与耗时，用于区分等待响应、模型推理、工具参数生成和工具执行等阶段；不展示原始思考文本。
- 点击取消会向后端提交终止请求，取消正在执行的轮次；已提交的数据不会自动回滚。
- 内置动作检索、文献检索、菜谱检索、档案与记忆管理、计划与训练管理、器械识别、时间查询和联网搜索工具。

### 2. 周计划与训练记录

- 档案包含目标、训练水平、每周训练天数、单次时长、伤病、训练场景及可用或不可用器械。
- 周计划以训练日和动作为单位管理，支持草拟、校验、保存、激活及动作修改。
- 代码校验器检查档案完整性、训练天数、动作有效性、器械限制、热身与放松、肌群容量及部分伤病风险。
- 支持记录实际训练，并以周视图、训练记录页和统计页展示进展。
- 计划保存和训练记录写入支持幂等处理，避免重复调用产生重复数据。

### 3. 训练分析与渐进调整

- 查看训练容量趋势、完成率与个人表现。
- 连续两次在不同训练日期完成同一处方全部组数并达到次数上限时，按规则提出上肢加 2.5 kg、下肢加 5 kg 的建议；徒手或未设置负重时调整次数区间。
- 连续两次未达到最低次数目标，且有明确目标重量时，建议减重 7.5%；缺组或未知重量不直接判定为失败。
- 对满足条件的连续三周停滞情况，检索同主要肌群、同器械的替换动作并重新校验。
- 用户可预览理由、选择候选并确认保存下周草稿；激活新版后归档旧版，保留历史记录。

### 4. 动作与文献知识库

- 动作资料来自 [free-exercise-db](https://github.com/yuhonas/free-exercise-db)，入库时可生成中文名、别名和动作要点。
- 文献库收录训练相关综述、荟萃分析等资料的核心观点摘录，与动作库分开管理。
- 支持自然语言查询，并按肌群、器械等元数据筛选动作。
- 回答引用可定位动作字段、具体步骤或文献片段，显示回答时保存的原文快照。
- 联网搜索用于补充知识库缺失信息；文献来源和筛选规则见 [文献库规范](app/knowledge/README.md)。

### 5. 营养与菜谱

- 菜谱来自项目内的 [meals.json](meals.json)，按整道菜建立结构化索引，保留食材、步骤、份量、热量、营养素及适用餐次。
- Agent 通过 `search_meals` 检索菜谱，支持自然语言查询及按菜谱分类、餐次筛选。菜谱事实可通过回答引用查看来源。
- 结合档案中的饮食偏好、习惯、限制及已确认的饮食记忆推荐菜谱。遇到训练与饮食的综合问题时，Agent 分别检索训练和菜谱资料，再给出搭配建议。
- 菜谱用于日常饮食参考。遇到过敏或配料信息不足时，提示无法确认菜谱是否适用。

### 6. 混合检索与重排序

动作与文献检索在向量检索与 BM25 召回、RRF 融合后支持 Reranker 重排。菜谱检索按分类和餐次筛选候选，经向量与 BM25 召回后使用 RRF 融合。

- **语义召回**：使用 bge-m3 向量与 Qdrant 匹配语义相关内容。
- **关键词召回**：使用 jieba 分词与 BM25 补充动作名称、器械等精确匹配。
- **重排序**：使用 bge-reranker 对融合后的候选进一步排序。
- **降级处理**：向量检索或重排不可用时提供降级结果与提示。
- **检索结果缓存**：动作、文献和菜谱检索共享 Redis 精确缓存（L1）和 Qdrant 语义缓存（L2），两级默认有效期均为一小时。L2 按知识库版本、筛选条件和检索参数隔离，只复用余弦相似度达到阈值的检索结果，并回填 L1。缓存保存文档 ID 与排序信息，LLM 仍根据当轮上下文生成回答。动作检索器另有进程内查询向量 LRU。
- **索引发布**：动作、文献与菜谱分别使用 Qdrant 集合和别名，完整写入并核对后切换版本。

### 7. 器械图片识别

- 每轮支持一张 JPEG、PNG 或 WebP 图片，默认最大 8 MiB、2000 万像素。
- 上传后纠正图片方向、压缩并移除 EXIF，长边最多保留 1600 像素。
- 视觉模型返回器械候选、可见特征和补拍建议；用户确认后，再从动作库查询适用动作。
- 输入区使用固定 88px 缩略图与悬浮删除按钮，历史消息支持图片回看和删除。
- 图片读写按用户鉴权，保存于本地文件目录，Docker 部署复用持久化卷。
- 图片识别轮次禁止写入档案、计划等业务数据，并跳过自动个人记忆提取；图片会发送到配置的模型服务商。

### 8. 个性化上下文与训练 Skill

- 按轮组织对话历史，结合 Token 预算进行滚动摘要，保留近期对话。
- 自动提取候选记忆，用户确认后生效。支持手动添加、编辑、拒绝、删除和临时记忆过期。
- 伤病、训练目标、训练偏好、器械和饮食习惯保存结构化字段及原文。训练偏好按偏好维度、对象和场景匹配，器械按训练地点和器械匹配，饮食习惯按日程、餐次和习惯类型匹配。
- 后端按用户查询全部有效记录，冲突查询独立于提示词条数上限。「我的记忆」在待确认项中显示将被替换的旧记录。确认时重新校验，在同一事务中启用新记录并归档旧记录。若记录已变化，需核对最新内容后重新确认。
- 器械和饮食习惯的档案编辑与记忆管理使用同一份已确认记录。确认「家里的哑铃卖了」后，家庭场景的动作检索和计划校验会排除哑铃，健身房场景仍按该地点的器械条件计算。一次性用餐不会写入长期习惯，临时安排按场景和有效期使用。
- 训练规则位于 [training-plan-design/SKILL.md](app/agent/skills/training-plan-design/SKILL.md)。
- 平时仅注入技能名称与描述；Agent 识别到计划制定、评估或调整需求后，通过只读工具加载完整正文。
- 技能正文仅用于当前轮上下文，后续规划按需重新加载；技能规则与文献检索、代码校验共同约束计划生成。

### 9. 评估与运行监控

- 离线检索评测支持 BM25、仅向量、混合检索和混合加重排对比，统计 Recall、MRR、nDCG 与延迟。
- Agent 评测在隔离的临时数据库中运行用例，检查工具调用与任务行为。
- 可选 RAGAS 在线评估在后台执行，当前支持忠实度与答案相关性，默认关闭。
- 监控页展示模型调用、Token 用量、耗时、检索与工具执行记录，并通过 request_id 关联请求。
- 管理员由服务端配置；费用估算需填写实际模型单价，未配置的模型标记为未定价。
- 评测方法见 [评测说明](eval/PROTOCOL.md)。当前不在 README 中声称未经复核的质量提升指标。

### 10. 账户与数据隔离

- 注册与登录使用密码哈希和 JWT 鉴权。
- 会话、档案、记忆、计划、训练记录及图片按用户隔离。
- API Key、JWT 密钥和数据库密码通过环境变量管理。
- Docker 默认仅发布前端 HTTP 端口，PostgreSQL、Qdrant 与 Redis 位于内部网络。
- 数据库结构由 Alembic 管理；已有无版本数据库通过显式检查与接管流程迁移。

### 11. 限流与并发控制

- **对话并发**：同一用户跨会话同时只能执行一轮对话。第二个并发请求返回 429。完成、出错或取消后释放对话锁，异常退出时由 Redis TTL 回收。
- **请求限流**：对话接口默认每用户每个固定 60 秒窗口允许 10 次请求。超过时返回 429 和 `Retry-After`。
- **Token 日预算**：对话开始前，按 UTC 日期查询该用户已记录的输入与输出 Token。达到默认 100,000 Token 后返回 429，并提示次日 00:00 UTC 重置。已开始的对话可以完成。
- **登录防护**：同一客户端 IP 与用户名在 15 分钟内累计 5 次失败时，锁定该组合 15 分钟并返回 423 和 `Retry-After`。锁定前登录成功会清空失败记录。

## 快速开始

### 前置要求

- 推荐使用 Docker Engine / Docker Desktop 和 Docker Compose v2.20+。
- 本地开发需要 Python 3.12+、Node.js 22 与 npm。
- 准备可用的 DeepSeek 模型 API Key，以及 Embedding / Reranker API Key；默认后两者使用 SiliconFlow。

### 方法一：Docker 部署（推荐）

**1. 获取项目**

```bash
git clone https://github.com/Nismozzz/FitnessPro.git
cd FitnessPro
```

**2. 配置环境变量**

首次部署时复制配置；已有 `.env` 时保留原文件。

```bash
cp .env.example .env
python -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_hex(32)); print('JWT_SECRET=' + secrets.token_urlsafe(48))"
```

把生成的两个值填入 `.env`，填写模型密钥，并核对 `config.yml` 中的模型、接口地址与功能开关。

**3. 构建并启动**

```bash
docker compose config --quiet
docker compose up -d --build
docker compose logs -f migrate ingest backend
```

Compose 会启动 PostgreSQL、Qdrant、Redis、数据库迁移任务、首次入库任务、FastAPI 后端及 Nginx 前端。入库任务会初始化动作、文献与菜谱索引。首次下载动作、翻译和生成向量可能耗时较长并产生 API 费用，已有完整数据时跳过相应入库步骤。`migrate` 与 `ingest` 完成后显示 `Exited (0)` 为正常状态。

已有部署更新代码后，重新运行 `docker compose up -d --build`。Compose 会在启动后端前应用尚未执行的 Alembic 迁移。对话任务表由 `0003` 创建，Agent 断点字段由 `0004` 添加。`0005` 添加结构化记忆字段并回填伤病和目标，`0006` 回填可识别的训练偏好、器械和饮食习惯，并纳入原档案中的器械和饮食习惯。含义不清或彼此冲突的记录保留在「我的记忆」中供用户核对。

**4. 访问应用**

```bash
docker compose ps -a
curl --fail http://localhost/health
```

访问 `http://localhost`，注册账号、填写训练档案后开始对话或创建计划。端口被占用时，在 `.env` 设置 `HTTP_PORT=8080`，改为访问 `http://localhost:8080`。

部署细节、卷持久化、备份、旧库接管与 Qdrant 迁移见 [Docker 部署说明](deploy/README.md)。

### 方法二：本地开发

**1. 安装后端依赖并配置密钥**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

填写 `.env` 中的模型密钥与 `JWT_SECRET`。也可以登录后在侧栏「连接设置」填写，密钥保存在本机，页面只显示末四位。默认业务数据库为 SQLite。当前 `config.yml` 的 Qdrant 主机名用于 Docker 网络；本地开发可将 `vector_store.type` 改为 `local`，使用本地向量索引，或将 `vector_store.url` 改为本机可访问的 Qdrant 地址。

给别人直接安装时，在项目根目录执行 `powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1`，生成 `release/FitnessPro-Setup.exe`。安装版的数据库和密钥写在 `%LOCALAPPDATA%\FitnessPro`。

本地和桌面安装版默认使用进程内锁与计数器。需要验证共享状态时，先启动 Redis 并在 `.env` 设置 `REDIS_URL=redis://localhost:6379/0`。配置 Redis 后，运行期间连接故障时受保护的请求返回 503。

**2. 初始化知识库并启动后端**

```bash
python -m scripts.ingest_exercises
python -m scripts.ingest_knowledge
python -m scripts.ingest_meals
uvicorn app.main:app --reload --workers 1
```

首次导入需要联网。可先使用 `python -m scripts.ingest_exercises --limit 20` 试跑。更换 Embedding 模型后需重新生成索引。

**3. 在另一个终端启动前端**

```bash
cd frontend
npm ci
npm run dev
```

| 入口 | 本地开发地址 |
| --- | --- |
| 前端 | http://localhost:5173 |
| 后端 | http://127.0.0.1:8000 |
| API 文档 | http://127.0.0.1:8000/docs |
| 健康检查 | http://127.0.0.1:8000/health |

前端开发服务器会将 `/api` 请求代理到后端。业务 API 统一使用 `/api/v1` 前缀；Docker 默认不直接发布后端端口。

### 测试与调试

```bash
# 项目根目录：后端测试
pytest

# 前端测试与生产构建
cd frontend
npm test
npm run build
```

阶段 E1 的接口回归默认使用进程内存储。将 `E1_TEST_REDIS_URL` 指向测试 Redis 实例或数据库后，运行 `pytest tests/test_request_limits.py tests/test_cancellation.py` 可追加 Redis 接口和跨客户端回归。

运行 `pytest tests/test_agent.py tests/test_turn_recovery.py` 可验证 Agent 从断点继续执行，以及进程在提交训练记录后退出时重试仅保留一条训练记录。

也可在项目根目录执行 `python -m scripts.chat_cli`，通过命令行调试对话，无需启动 HTTP 服务。

安全回归覆盖用户输入、检索文档及搜索结果三类提示注入，以及膝、肩、腰、腕、踝伤病约束和就医提示。`pytest tests/test_safety.py tests/test_web_search.py` 验证权限边界、真实工具数据通路与评分反例；11 条真实模型评测的运行方式见 [安全回归评测](eval/PROTOCOL.md#安全回归评测)。离线测试通过不代表真实模型已通过安全评测。

## 配置说明

### 1. 环境变量（.env）

配置模板见 [.env.example](.env.example)。

| 变量 | 用途 |
| --- | --- |
| `LLM_API_KEY` | Normal 模型密钥 |
| `FAST_LLM_API_KEY` | Fast 模型密钥，当前视觉模型复用此值 |
| `EMBEDDING_API_KEY` | Embedding 服务密钥 |
| `RERANKER_API_KEY` | 重排序服务密钥 |
| `JWT_SECRET` | 登录令牌签名密钥 |
| `POSTGRES_PASSWORD` | Docker 首次初始化 PostgreSQL 的密码 |
| `HTTP_PORT` | 可选，Docker 前端端口，默认 80 |
| `REDIS_URL` | 可选，本地 Redis 连接地址，Compose 默认使用 `redis://redis:6379/0` |
| `DATABASE_URL` | 可选，覆盖本地配置的业务数据库连接；Compose 已指定内部 PostgreSQL 连接 |
| `DEEPSEEK_SEARCH_API_KEY` | 当前配置的联网搜索密钥，可填写同一 DeepSeek Key；或将 `web_search.api_key_env` 改为 `LLM_API_KEY` 直接复用 |

`.env` 不应提交到版本库。修改环境变量后需重建容器实例以加载新值；修改现有 PostgreSQL 卷对应的 `.env` 密码不会自动修改数据库角色密码。

### 2. 主配置文件（config.yml）

[config.yml](config.yml) 保存模型、检索、上下文、图片、评估、超时与限流等非敏感参数。

| 配置项 | 当前用途与默认设置 |
| --- | --- |
| `llm.fast` | `deepseek-flash`，关闭思考，用于快速回答及摘要、记忆提取、翻译等辅助任务 |
| `llm.normal` | `deepseek-v4-pro`，开启思考，`reasoning_effort: low` |
| `llm.vision` | `deepseek-flash`，关闭思考，复用 `FAST_LLM_API_KEY` |
| `vision` | 器械图片开关、存储路径、大小、像素与缩图限制，当前启用 |
| `vector_store` | 默认 Qdrant，Docker 地址为 `http://qdrant:6333`，支持切换为 `local` |
| `embedding` / `reranker` | 默认 SiliconFlow 的 bge-m3 / bge-reranker-v2-m3 |
| `retrieval` | 向量与关键词召回数量、RRF 参数及返回数量 |
| `retrieval_cache` | 缓存开关、L1/L2 TTL、L2 相似度阈值及缓存请求超时。L1 需要 `REDIS_URL`，L2 需要 Qdrant 和可用的 Embedding，默认阈值为 `0.97` |
| `context` | 历史 Token 预算、压缩阈值、近期轮数及工具结果预算 |
| `memory` | 自动候选提取、临时记忆 TTL 与上下文注入数量。注入上限仅用于提示词 |
| `agent` | 最大迭代次数、工具超时、整轮超时与最终回答预留时间 |
| `limits` | 对话频率 `chat_requests: 10` / `chat_window_seconds: 60`，日预算 `daily_llm_tokens: 100000`，登录阈值 `login_failures: 5` / `login_window_seconds: 900` |
| `knowledge` | 文献原始资料、索引路径及分块大小 |
| `nutrition` | 菜谱原始资料 `meals.json` 与索引路径 `data/nutrition/index` |
| `web_search` | DeepSeek 联网搜索开关、密钥环境变量名与超时 |
| `evaluation` | 可选 RAGAS 在线评估，默认关闭 |
| `observability` | 管理员用户 ID、货币、模型单价与离线报告路径 |

模型服务需支持对应能力：文本 Agent 使用工具调用，视觉接口需要支持图片输入及 JSON 输出。各模型的 `extra_body` 控制思考等供应商扩展参数，切换服务商时需一并核对。

Docker 将 `config.yml` 只读挂载到后端。修改该文件后执行 `docker compose restart backend`；修改业务代码或前端代码后，需重新构建镜像并更新容器，Git 提交与推送不会自动部署。

### 3. 项目结构与数据存储

```text
app/
  agent/           Agent 循环、工具、引用与训练 Skill
  api/             HTTP 路由
  auth/            密码哈希与 JWT 鉴权
  context/         历史分组、上下文预算与摘要压缩
  conversation/    会话、消息、任务状态与断点存储
  database/        ORM 模型与数据库会话
  evaluation/      在线 RAGAS 评估
  knowledge/       文献分块、索引与检索
  llm/             模型接口与 Token 估算
  memory/          候选记忆提取、结构化冲突校验与归档
  nutrition/       菜谱结构化入库与混合检索
  observability/   请求追踪、调用记录与统计
  rag/             动作混合检索与 Qdrant 存储
  request_limits.py  对话锁、请求计数与登录失败记录
  training/        计划校验、训练记录、统计与渐进调整
  users/           用户档案
  vision/          图片处理与器械识别
frontend/          React 页面与组件测试
migrations/        Alembic 数据库迁移
scripts/           入库、评测、命令行调试与部署初始化
tests/             后端测试
eval/              评测用例与评分说明
deploy/            Docker 部署说明
compose.yaml       服务编排
config.yml         非敏感配置
meals.json         原始菜谱数据
```

Docker 使用 `postgres_data` 保存业务数据、`qdrant_data` 保存向量数据、`app_data` 保存原始资料、索引文件及器械图片，`redis_data` 保存带过期时间的锁与计数。停止或重建容器会保留命名卷；`docker compose down -v` 会删除这些卷。

## 未来规划

- [x] 智能对话、工具调用与会话管理
- [x] 动作及文献双知识库、混合检索与来源引用
- [x] 用户档案、结构化记忆冲突处理、候选记忆确认与上下文压缩
- [x] 周计划、规则校验、训练记录与统计
- [x] 基于记录的下周调整建议与计划版本管理
- [x] 训练 Skill 的按需加载
- [x] 器械图片识别与确认后的动作推荐
- [x] 营养问答、菜谱结构化入库与独立 meals 向量索引
- [x] 任务取消、模型阶段与耗时展示
- [x] 对话任务持久化、Agent 断点恢复与流式重连
- [x] 运行监控、离线评测与可选在线评估
- [x] Docker Compose 部署、Alembic 迁移与 Qdrant 持久化
- [ ] 增加未引用图片的过期清理与保留策略
- [x] 完善提示注入、伤病约束等场景的测试覆盖
- [x] 阶段 E1 的对话并发控制、请求限流、Token 日预算与登录锁定
- [ ] 将取消任务注册表与后台任务迁移到共享存储


活动对话的 SSE 事件、取消任务注册表及后台任务位于进程内，部署保持单 worker。进程重启后，未完成的摘要、记忆提取等后台任务需要后续请求重新触发。
