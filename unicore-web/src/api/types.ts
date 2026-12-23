/** UniCore 控制面 API 类型（对齐 app/schemas.py 与 app/routers/*）。 */

export interface Overview {
  agent_base: string;
  multi_node: boolean;
  nodes: { total: number; online: number };
  instances: {
    total: number;
    running: number;
    stopped: number;
    failed: number;
    creating: number;
    queued: number;
    by_status: Record<string, number>;
  };
  sessions: { total: number; active: number; pending: number; closed: number };
  templates: { total: number };
  images: { total: number };
  profiles: { total: number };
  platforms: { total: number; active: number };
  queue: Array<{ session_no: string; name: string; status: string }>;
  events: EventItem[];
}

export interface InstanceItem {
  instance_no: string;
  name: string;
  status: string;
  runtime_type: string;
  runtime_class: string;
  access_mode?: string;
  access_port?: number | null;
  access_path?: string | null;
  cpu: number;
  memory_mb: number;
  image_ref?: string;
  session_no: string;
  external_user_id: string;
  template_code?: string | null;
  platform_id?: string | null;
  node_id?: string | null;
  node_name?: string | null;
  workspace_no?: string | null;
  created_at: string;
  started_at?: string | null;
  expires_at?: string | null;
  last_error?: string | null;
}

export interface InstanceOut {
  instance_no: string;
  name: string;
  runtime_type: string;
  status: string;
  runtime_class: string;
  access_mode?: string;
  access_port?: number | null;
  access_path?: string | null;
  cpu: number;
  memory_mb: number;
  runtime_ref?: string | null;
  node_id?: string | null;
  workspace_id?: string | null;
  created_at: string;
  started_at?: string | null;
  stopped_at?: string | null;
  expires_at?: string | null;
  last_error?: string | null;
}

export interface SessionDetail {
  session_no: string;
  name: string;
  external_user_id: string;
  external_ref?: Record<string, unknown>;
  template_code?: string | null;
  status: string;
  ttl_seconds: number;
  expires_at?: string | null;
  created_at: string;
  closed_at?: string | null;
  closed_reason?: string | null;
  instances: InstanceOut[];
}

export interface SessionListOut {
  items: SessionDetail[];
  total: number;
}

export interface AccessOut {
  session_no: string;
  instance_no: string;
  kind: 'desktop' | 'web' | 'terminal';
  url: string;
  expires_at: string;
}

export interface LogsOut {
  session_no: string;
  instance_no: string;
  exists: boolean;
  content: string;
  size: number;
  truncated: boolean;
}

export interface FileEntry {
  name: string;
  path: string;
  type: 'file' | 'dir' | string;
  size?: number | null;
  modified_at?: string | null;
}

export interface FileListOut {
  path: string;
  parent?: string | null;
  entries: FileEntry[];
  truncated?: boolean;
}

export interface FileContentOut {
  path: string;
  content: string;
  size?: number;
  sha256?: string | null;
  modified_at?: string | null;
}

export interface TemplateRelease {
  id: string;
  template_id: string;
  version: string;
  image_version_id?: string | null;
  image_ref: string;
  image_digest?: string | null;
  cpu: number;
  memory_mb: number;
  runtime_class: string;
  access_mode?: string;
  access_port?: number | null;
  access_path?: string | null;
  mount_path?: string;
  command?: string[] | string | null;
  env?: Record<string, string>;
  probe_path?: string | null;
  probe_timeout_seconds?: number;
  allow_reset: boolean;
  notes?: string | null;
  status: string;
  published_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface TemplateOut {
  id: string;
  code: string;
  name: string;
  description?: string | null;
  runtime_type: string;
  status: string;
  created_at: string;
  updated_at: string;
  releases: TemplateRelease[];
  latest_release?: TemplateRelease | null;
  authorized_platform_ids: string[];
}

export interface TemplateListOut {
  items: TemplateOut[];
  total: number;
}

export interface ImageVersion {
  id: string;
  image_id: string;
  version: string;
  image_ref: string;
  digest?: string | null;
  size_bytes: number;
  os_release?: string | null;
  registry_id?: string | null;
  repository?: string | null;
  arch?: string | null;
  source?: string;
  extras?: Record<string, unknown>;
  desktop_user?: string | null;
  notes?: string | null;
  status: string;
  published_at?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ImageOut {
  id: string;
  name: string;
  description?: string | null;
  runtime_type: string;
  base_os?: string | null;
  desktop?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  versions: ImageVersion[];
  latest_version?: ImageVersion | null;
}

export interface ImageListOut {
  items: ImageOut[];
  total: number;
}

export interface RegistryHealth {
  ok?: boolean;
  node?: string;
  alert?: boolean;
  cached?: boolean;
  sample?: string[];
  failures?: number;
  successes?: number;
  checked_at?: string;
  repositories?: number;
  project_access?: boolean;
  checked_version?: string;
  data_free_bytes?: number;
  error?: string;
}

export interface RegistryItem {
  id: string;
  code: string;
  name: string;
  type: string;
  endpoint: string;
  username?: string | null;
  insecure: boolean;
  workshop_default?: boolean;
  status: string;
  project?: string | null;
  configured?: boolean;
  health?: RegistryHealth;
  created_at: string;
  updated_at: string;
}

export interface RegistryListOut {
  items: RegistryItem[];
  total: number;
}

export interface RegistryArtifact {
  digest: string;
  tags: string[];
  size_bytes?: number;
  pushed_at?: string | null;
}

export interface ResourceProfile {
  id: string;
  name: string;
  cpu: number;
  memory_mb: number;
  description?: string | null;
  enabled: boolean;
  is_default: boolean;
  sort_order: number;
  created_at?: string;
  updated_at?: string;
}

export interface ResourceProfileListOut {
  items: ResourceProfile[];
  total: number;
}

export interface PlatformOut {
  id: string;
  code: string;
  name: string;
  callback_url?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface PlatformListOut {
  items: PlatformOut[];
  total: number;
}

export interface PlatformCredential {
  id: string;
  platform_id: string;
  kid: string;
  algorithm?: string;
  status: string;
  created_at: string;
  revoked_at?: string | null;
}

export interface PlatformQuota {
  platform_id?: string;
  max_sessions: number;
  max_desktops: number;
  max_headless: number;
  max_cpu: number;
  max_memory_mb: number;
}

export interface PlatformDetail {
  platform: PlatformOut;
  credentials: PlatformCredential[];
  quota: PlatformQuota;
}

export interface NodeOut {
  id: string;
  name: string;
  endpoint: string;
  status: string;
  cpu_total: number;
  cpu_allocated: number;
  memory_mb_total: number;
  memory_mb_allocated: number;
  disk_gb_total?: number;
  last_heartbeat_at?: string | null;
  last_error?: string | null;
}

export interface EventItem {
  created_at: string;
  event: string;
  actor?: string | null;
  detail?: Record<string, unknown> | null;
  instance_no?: string;
  session_no?: string;
  external_user_id?: string | null;
  instance_id?: string;
}

export interface ImagePullTask {
  task_id?: string;
  id?: string;
  status: string;
  message?: string;
  version_id?: string;
  node_key?: string;
  attempts?: number;
}


/* ============================ 使用手册（SOP 文档） ============================ */

export interface GuideDocMark {
  x: number;
  y: number;
  w: number;
  h: number;
  text: string;
}

export type GuideDocBlock =
  | { type: 'p' | 'h' | 'note' | 'code'; text: string }
  | { type: 'steps'; items: string[] }
  | { type: 'image'; src: string; alt?: string; marks?: GuideDocMark[] };

export interface GuideDoc {
  id: string;
  slug: string;
  title: string;
  module: string;
  summary?: string | null;
  sort_order: number;
  status: string;
  content: GuideDocBlock[];
  created_at: string;
  updated_at: string;
}

export interface GuideDocListOut {
  items: GuideDoc[];
  total: number;
}


/* ============================ 镜像构建（Dockerfile → Harbor） ============================ */

export interface ImageBuild {
  id: string;
  name: string;
  registry_id: string;
  repository: string;
  tag: string;
  version: string;
  base_image_version_id: string;
  base_image_ref: string;
  instructions: string;
  allow_network: boolean;
  description?: string | null;
  image_name: string;
  status: string;
  log: string;
  digest?: string | null;
  size_bytes?: number | null;
  image_id?: string | null;
  image_version_id?: string | null;
  error?: string | null;
  created_by: string;
  created_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  updated_at: string;
}

export interface ImageBuildListOut {
  items: ImageBuild[];
  total: number;
}
