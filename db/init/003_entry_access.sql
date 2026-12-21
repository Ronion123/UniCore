-- ============================================================================
-- 003_entry_access.sql — 启动项（模板版本）入口与挂载配置
-- 2026-12-21
--
-- 背景：启动项原来只有 runtime_class（interactive_desktop / headless）。
-- 纯容器平台需要声明「怎么进容器」与「容器怎么挂工作区/启动」：
--   access_mode   入口类型：vnc（KasmVNC 桌面）/ http（code-server 等网页）/ none（无入口）
--   access_port   容器内服务端口（http 默认 8080；vnc = 6901 由 Agent 固定）
--   access_path   http 入口的根路径（可选，如 / 或 /code）
--   mount_path    容器内工作区挂载点：默认 /workspace；可配 /home/coder/project 等
--   command       http / none 入口的自定义启动命令（JSON 数组或字符串，空=镜像默认入口）
--   env           额外环境变量（JSON 对象，仅字符串值；空={}）
--   probe_path    http 入口就绪探测路径（默认 /）
--   probe_timeout_seconds  http 入口就绪探测超时（默认 60）
--
-- 兼容：旧数据 access_mode 全部回填：
--   runtime_class = interactive_desktop → vnc
--   runtime_class = headless            → none
--   runtime_class = batch               → none
-- ============================================================================

BEGIN;

ALTER TABLE template_release
  ADD COLUMN IF NOT EXISTS access_mode VARCHAR(12) NOT NULL DEFAULT 'vnc',
  ADD COLUMN IF NOT EXISTS access_port INTEGER,
  ADD COLUMN IF NOT EXISTS access_path VARCHAR(200),
  ADD COLUMN IF NOT EXISTS mount_path VARCHAR(300) NOT NULL DEFAULT '/workspace',
  ADD COLUMN IF NOT EXISTS command JSONB,
  ADD COLUMN IF NOT EXISTS env JSONB NOT NULL DEFAULT '{}'::jsonb,
  ADD COLUMN IF NOT EXISTS probe_path VARCHAR(200),
  ADD COLUMN IF NOT EXISTS probe_timeout_seconds INTEGER NOT NULL DEFAULT 60;

UPDATE template_release
   SET access_mode = 'none'
 WHERE runtime_class IN ('headless', 'batch')
   AND access_mode = 'vnc';

-- 实例级入口快照：创建会话时从模板发布版本复制，之后模板改版不影响已有实例
ALTER TABLE instance
  ADD COLUMN IF NOT EXISTS access_mode VARCHAR(12) NOT NULL DEFAULT 'vnc',
  ADD COLUMN IF NOT EXISTS access_port INTEGER,
  ADD COLUMN IF NOT EXISTS access_path VARCHAR(200);

UPDATE instance i
   SET access_mode = 'none'
  FROM session s
  JOIN template_release r ON r.id = s.template_release_id
 WHERE s.id = i.session_id
   AND r.access_mode = 'none'
   AND i.access_mode = 'vnc';

COMMIT;
