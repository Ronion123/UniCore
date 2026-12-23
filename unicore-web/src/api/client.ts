/**
 * 控制面 API 客户端。
 *
 * 基址规则（兼容两种部署）：
 * - HTTPS 网关（18443）：同源 `/api/admin/v1/runtime`（nginx 反代到 control）；
 * - HTTP 旧栈（18080 控制台 + 18000 API）：`http://<host>:18000`；
 * - 可用 `?api=http://host:18000` 显式覆盖。
 */

export const API_BASE: string = (() => {
  const override = new URLSearchParams(window.location.search).get('api');
  if (override) return override.replace(/\/$/, '');
  if (window.location.protocol === 'https:') return window.location.origin;
  if (window.location.port === '18000') return window.location.origin;
  return `${window.location.protocol}//${window.location.hostname}:18000`;
})();

const RT_ROOT = `${API_BASE}/api/admin/v1/runtime`;

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  method?: string;
  headers?: Record<string, string>;
  query?: Record<string, QueryValue>;
  body?: unknown;
  form?: Record<string, QueryValue>;
}

function buildQuery(query?: Record<string, QueryValue>): string {
  if (!query) return '';
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue;
    sp.append(key, String(value));
  }
  const text = sp.toString();
  return text ? `?${text}` : '';
}

async function parseError(res: Response): Promise<ApiError> {
  let detail: unknown;
  let message = `请求失败（HTTP ${res.status}）`;
  try {
    const data = (await res.json()) as { detail?: unknown };
    detail = data?.detail ?? data;
    if (typeof detail === 'string') {
      message = detail;
    } else if (Array.isArray(detail)) {
      const parts = detail
        .map((item) => (item && typeof item === 'object' && 'msg' in item ? String((item as { msg?: unknown }).msg ?? '') : ''))
        .filter(Boolean);
      if (parts.length) message = parts.join('；');
    } else if (detail && typeof detail === 'object' && 'message' in detail) {
      message = String((detail as { message?: unknown }).message ?? message);
    }
  } catch {
    try {
      const text = await res.text();
      if (text) message = text.slice(0, 300);
    } catch {
      /* ignore */
    }
  }
  return new ApiError(message, res.status, detail);
}

export async function request<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', query, body, form } = options;
  const headers: Record<string, string> = { ...options.headers };
  let payload: BodyInit | undefined;

  if (form) {
    headers['Content-Type'] = 'application/x-www-form-urlencoded;charset=UTF-8';
    const sp = new URLSearchParams();
    for (const [key, value] of Object.entries(form)) {
      if (value === undefined || value === null) continue;
      sp.append(key, String(value));
    }
    payload = sp.toString();
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json';
    payload = JSON.stringify(body);
  }

  let res: Response;
  try {
    res = await fetch(`${RT_ROOT}${path}${buildQuery(query)}`, { method, headers, body: payload });
  } catch (err) {
    throw new ApiError(`无法连接控制面：${(err as Error).message}`, 0);
  }
  if (!res.ok) throw await parseError(res);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    return text as unknown as T;
  }
}

export const api = {
  get<T>(path: string, query?: Record<string, QueryValue>): Promise<T> {
    return request<T>(path, { query });
  },
  post<T>(path: string, body?: unknown, query?: Record<string, QueryValue>): Promise<T> {
    return request<T>(path, { method: 'POST', body, query });
  },
  put<T>(path: string, body?: unknown, query?: Record<string, QueryValue>): Promise<T> {
    return request<T>(path, { method: 'PUT', body, query });
  },
  patch<T>(path: string, body?: unknown): Promise<T> {
    return request<T>(path, { method: 'PATCH', body });
  },
  del<T = void>(path: string, query?: Record<string, QueryValue>): Promise<T> {
    return request<T>(path, { method: 'DELETE', query });
  },
  /** application/x-www-form-urlencoded（文件写入等 FastAPI Form 端点） */
  form<T>(path: string, form: Record<string, QueryValue>, opts?: { method?: string; query?: Record<string, QueryValue> }): Promise<T> {
    return request<T>(path, { method: opts?.method ?? 'POST', form, query: opts?.query });
  },
  /** multipart 上传 */
  async upload<T>(path: string, file: File, fields: Record<string, string> = {}): Promise<T> {
    const fd = new FormData();
    fd.append('file', file);
    for (const [k, v] of Object.entries(fields)) fd.append(k, v);
    let res: Response;
    try {
      res = await fetch(`${RT_ROOT}${path}`, { method: 'POST', body: fd });
    } catch (err) {
      throw new ApiError(`无法连接控制面：${(err as Error).message}`, 0);
    }
    if (!res.ok) throw await parseError(res);
    const text = await res.text();
    return (text ? JSON.parse(text) : undefined) as T;
  },
};
