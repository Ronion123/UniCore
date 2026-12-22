import { useEffect, useMemo, useState } from 'react';
import { App as AntdApp, Checkbox, Form, Input, InputNumber, Modal, Select } from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { ImageOut, PlatformOut, TemplateOut, TemplateRelease } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { ACCESS_LABEL, RELEASE_STATUS, RUNTIME_CLASS, fmtMem, shortRef } from '../utils/format';

interface ReleaseForm {
  version: string;
  image_version_id: string;
  cpu: number;
  memory_mb: number;
  runtime_class: string;
  access_mode: string;
  access_port?: number;
  access_path?: string;
  mount_path?: string;
  command?: string;
  env?: string;
  probe_path?: string;
  probe_timeout_seconds?: number;
  allow_reset?: boolean;
  notes?: string;
}

function releaseStatusChip(status: string) {
  const [label, tone] = RELEASE_STATUS[status] || [status, ''];
  return <Chip tone={tone}>{label}</Chip>;
}

export default function TemplatesPage() {
  const { message, modal } = AntdApp.useApp();
  const state = useAsync<{ templates: TemplateOut[]; platforms: PlatformOut[]; images: ImageOut[] }>(
    async () => {
      const [t, p, i] = await Promise.all([
        api.get<{ items: TemplateOut[] }>('/templates'),
        api.get<{ items: PlatformOut[] }>('/platforms'),
        api.get<{ items: ImageOut[] }>('/images'),
      ]);
      return { templates: t.items || [], platforms: p.items || [], images: i.items || [] };
    },
    [],
  );
  const [tplModalOpen, setTplModalOpen] = useState(false);
  const [releaseFor, setReleaseFor] = useState<TemplateOut | null>(null);
  const [authFor, setAuthFor] = useState<TemplateOut | null>(null);

  const templates = state.data?.templates || [];
  const platforms = state.data?.platforms || [];
  const images = state.data?.images || [];
  const platformCode = useMemo(() => {
    const map: Record<string, string> = {};
    for (const p of platforms) map[p.id] = p.code;
    return map;
  }, [platforms]);

  function publishRelease(r: TemplateRelease) {
    api
      .post(`/releases/${encodeURIComponent(r.id)}/publish`)
      .then(() => {
        message.success(`已发布 ${r.version}`);
        state.reload();
      })
      .catch((e: Error) => message.error(e.message || '发布失败'));
  }

  function disableRelease(r: TemplateRelease) {
    api
      .post(`/releases/${encodeURIComponent(r.id)}/disable`)
      .then(() => {
        message.success(`已停用 ${r.version}`);
        state.reload();
      })
      .catch((e: Error) => message.error(e.message || '停用失败'));
  }

  function deleteTemplate(t: TemplateOut) {
    modal.confirm({
      title: '删除模板',
      content: `删除模板 ${t.code}（${t.name}）及其全部发布版本？此操作不可恢复。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/templates/${encodeURIComponent(t.id)}`);
          message.success('已删除模板 ' + t.code);
          state.reload();
        } catch (e) {
          message.error((e as Error).message || '删除失败');
        }
      },
    });
  }

  return (
    <>
      <PageHead
        title="模板"
        subtitle="环境模板由「镜像版本 + 规格 + 入口」组成；发布后可由平台授权使用。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button className="btn btn--primary" type="button" onClick={() => setTplModalOpen(true)}>
              <PlusOutlined /> 新建模板
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && templates.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有模板"
            hint="新建模板 → 新建版本（选镜像版本、规格与入口）→ 发布 → 授权平台。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => setTplModalOpen(true)}>
                新建模板
              </button>
            }
          />
        </div>
      ) : null}

      {templates.map((t) => {
        const auths = (t.authorized_platform_ids || []).map((pid) => platformCode[pid] || pid);
        return (
          <div className="panel" key={t.id}>
            <div className="tpl-hd">
              <h2>{t.name}</h2>
              <span className="code">{t.code}</span>
              <Chip tone={t.status === 'published' ? 'ok' : ''}>
                {t.status === 'published' ? '已发布' : t.status === 'draft' ? '草稿' : '已停用'}
              </Chip>
              <span className="actions">
                <button className="btn btn--sm" type="button" onClick={() => setReleaseFor(t)}>
                  新建版本
                </button>
                <button className="btn btn--sm" type="button" onClick={() => setAuthFor(t)}>
                  授权平台
                </button>
                <button className="btn btn--sm btn--danger" type="button" onClick={() => deleteTemplate(t)}>
                  删除
                </button>
              </span>
            </div>
            <p className="tpl-desc">
              {t.description || '（无描述）'}
              <span style={{ marginLeft: 12 }}>
                授权平台：
                {auths.length ? (
                  auths.map((code) => (
                    <span key={code} className="chip" style={{ marginRight: 4 }}>
                      {code}
                    </span>
                  ))
                ) : (
                  <span className="muted">未授权</span>
                )}
              </span>
            </p>

            {t.releases.length === 0 ? (
              <div className="panel__bd" style={{ paddingTop: 0 }}>
                <Empty title="还没有发布版本" hint="点「新建版本」选择镜像版本、规格与入口。" />
              </div>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>版本</th>
                      <th>状态</th>
                      <th>镜像</th>
                      <th>规格 · 入口</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {t.releases.map((r) => (
                      <tr key={r.id}>
                        <td className="mono">v{r.version}</td>
                        <td>{releaseStatusChip(r.status)}</td>
                        <td>
                          <span className="mono" title={r.image_ref}>
                            {shortRef(r.image_ref, 58)}
                          </span>
                        </td>
                        <td>
                          <span className="mono">
                            {r.cpu}C / {fmtMem(r.memory_mb)} · {ACCESS_LABEL[r.access_mode || 'vnc'] || r.access_mode}
                            {r.access_port ? ` · :${r.access_port}` : ''}
                          </span>
                        </td>
                        <td className="act">
                          {r.status === 'draft' ? (
                            <button className="btn btn--sm" type="button" onClick={() => publishRelease(r)}>
                              发布
                            </button>
                          ) : null}
                          {r.status === 'published' ? (
                            <button className="btn btn--sm" type="button" onClick={() => disableRelease(r)}>
                              停用
                            </button>
                          ) : null}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        );
      })}

      <TemplateCreateModal
        open={tplModalOpen}
        onClose={() => setTplModalOpen(false)}
        onDone={() => {
          setTplModalOpen(false);
          state.reload();
        }}
      />

      {releaseFor ? (
        <ReleaseCreateModal
          template={releaseFor}
          images={images}
          onClose={() => setReleaseFor(null)}
          onDone={() => {
            setReleaseFor(null);
            state.reload();
          }}
        />
      ) : null}

      {authFor ? (
        <AuthorizeModal
          template={authFor}
          platforms={platforms}
          onClose={() => setAuthFor(null)}
          onDone={() => {
            setAuthFor(null);
            state.reload();
          }}
        />
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ */
/* 新建模板                                                            */
/* ------------------------------------------------------------------ */

function TemplateCreateModal({
  open,
  onClose,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<{ code: string; name: string; description?: string }>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (open) form.resetFields();
  }, [open, form]);

  async function submit() {
    try {
      const v = await form.validateFields();
      setBusy(true);
      await api.post('/templates', {
        code: v.code.trim().toLowerCase(),
        name: v.name.trim(),
        description: v.description?.trim() || null,
      });
      message.success('已创建模板 ' + v.code);
      onDone();
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error((e as Error).message || '创建失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open={open} title="新建模板" onCancel={onClose} footer={null} destroyOnClose width={520}>
      <Form form={form} layout="vertical" onFinish={submit}>
        <Form.Item
          label="模板 code"
          name="code"
          rules={[
            { required: true, message: '请填写模板 code' },
            { pattern: /^[a-z0-9][a-z0-9-]{1,79}$/, message: '只允许小写字母/数字/连字符，2~80 位' },
          ]}
        >
          <Input placeholder="例如 code-server" maxLength={80} />
        </Form.Item>
        <Form.Item label="模板名称" name="name" rules={[{ required: true, message: '请填写模板名称' }]}>
          <Input placeholder="例如 code-server Web IDE" maxLength={120} />
        </Form.Item>
        <Form.Item label="描述（可选）" name="description">
          <Input.TextArea rows={2} maxLength={300} />
        </Form.Item>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? '创建中…' : '创建模板'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* 新建模板版本                                                        */
/* ------------------------------------------------------------------ */

function ReleaseCreateModal({
  template,
  images,
  onClose,
  onDone,
}: {
  template: TemplateOut;
  images: ImageOut[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<ReleaseForm>();
  const [busy, setBusy] = useState(false);
  const accessMode = Form.useWatch('access_mode', form);

  const imageOptions = useMemo(() => {
    const out: Array<{ value: string; label: string }> = [];
    for (const img of images) {
      for (const v of img.versions || []) {
        if (v.status === 'published') {
          out.push({
            value: v.id,
            label: `${img.name} · v${v.version} · ${v.source === 'registry' ? '仓库' : '手工'} · ${shortRef(v.image_ref, 46)}`,
          });
        }
      }
    }
    return out;
  }, [images]);

  useEffect(() => {
    const lr = template.latest_release;
    form.setFieldsValue({
      version: '',
      image_version_id: lr?.image_version_id || undefined,
      cpu: lr?.cpu ?? 2,
      memory_mb: lr?.memory_mb ?? 2048,
      runtime_class: lr?.runtime_class || 'interactive_desktop',
      access_mode: lr?.access_mode || 'vnc',
      access_port: lr?.access_port ?? 8080,
      access_path: lr?.access_path || '',
      mount_path: lr?.mount_path || '',
      command: Array.isArray(lr?.command) ? JSON.stringify(lr?.command) : '',
      env: lr?.env && Object.keys(lr.env).length ? JSON.stringify(lr.env) : '',
      probe_path: lr?.probe_path || '',
      probe_timeout_seconds: lr?.probe_timeout_seconds ?? 60,
      allow_reset: !!lr?.allow_reset,
      notes: '',
    });
  }, [template, form]);

  async function submit() {
    try {
      const v = await form.validateFields();
      let command: string[] | null = null;
      const cmdText = (v.command || '').trim();
      if (cmdText) {
        try {
          const parsed = JSON.parse(cmdText);
          command = Array.isArray(parsed) ? parsed.map(String) : [String(parsed)];
        } catch {
          message.error('启动命令必须是 JSON 数组，例如 ["--auth","none"]');
          return;
        }
      }
      let env: Record<string, string> | null = null;
      const envText = (v.env || '').trim();
      if (envText) {
        try {
          const parsed = JSON.parse(envText);
          if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
            message.error('环境变量必须是 JSON 对象，例如 {"KEY":"value"}');
            return;
          }
          env = Object.fromEntries(Object.entries(parsed).map(([k, val]) => [k, String(val)]));
        } catch {
          message.error('环境变量必须是 JSON 对象，例如 {"KEY":"value"}');
          return;
        }
      }
      const payload: Record<string, unknown> = {
        version: v.version.trim(),
        image_version_id: v.image_version_id,
        cpu: v.cpu,
        memory_mb: v.memory_mb,
        runtime_class: v.runtime_class,
        access_mode: v.access_mode,
        allow_reset: !!v.allow_reset,
        notes: v.notes?.trim() || null,
      };
      if (v.access_mode === 'http') payload.access_port = v.access_port || 8080;
      if (v.access_path?.trim()) payload.access_path = v.access_path.trim();
      if (v.mount_path?.trim()) payload.mount_path = v.mount_path.trim();
      if (command) payload.command = command;
      if (env) payload.env = env;
      if (v.probe_path?.trim()) payload.probe_path = v.probe_path.trim();
      if (v.probe_timeout_seconds) payload.probe_timeout_seconds = v.probe_timeout_seconds;

      setBusy(true);
      await api.post(`/templates/${encodeURIComponent(template.id)}/releases`, payload);
      message.success(`已创建版本 v${v.version}（草稿），记得点「发布」`);
      onDone();
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error((e as Error).message || '创建失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      title={`新建模板版本 · ${template.code}`}
      onCancel={onClose}
      footer={null}
      width={760}
      destroyOnClose
    >
      <p className="hint" style={{ marginTop: 0 }}>
        发布后版本不可修改，可停用后新建版本；镜像版本发布时固定 image_ref 与 digest。
      </p>
      <Form form={form} layout="vertical" onFinish={submit}>
        <div className="form-grid">
          <Form.Item
            label="版本号"
            name="version"
            rules={[{ required: true, message: '请填写版本号' }]}
          >
            <Input placeholder="1.0.0" maxLength={40} />
          </Form.Item>
          <Form.Item
            label="镜像版本（已发布）"
            name="image_version_id"
            rules={[{ required: true, message: '请选择已发布镜像版本' }]}
          >
            <Select
              showSearch
              optionFilterProp="label"
              placeholder={imageOptions.length ? '选择已发布镜像版本' : '没有已发布镜像版本，请先到「镜像」发布'}
              options={imageOptions}
            />
          </Form.Item>
        </div>

        <div className="form-grid form-grid--3">
          <Form.Item label="CPU 核" name="cpu" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1} max={16} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="内存 MB" name="memory_mb" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1024} max={32768} step={512} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="运行时形态" name="runtime_class">
            <Select
              options={[
                { value: 'interactive_desktop', label: '交互桌面' },
                { value: 'headless', label: '无头' },
                { value: 'batch', label: '批处理' },
              ]}
            />
          </Form.Item>
        </div>

        <div className="form-grid form-grid--3">
          <Form.Item label="入口类型" name="access_mode">
            <Select
              options={[
                { value: 'vnc', label: 'VNC 桌面（KasmVNC）' },
                { value: 'http', label: '网页（code-server / Jupyter 等）' },
                { value: 'none', label: '无入口' },
              ]}
            />
          </Form.Item>
          <Form.Item label="入口端口（http 默认 8080）" name="access_port">
            <InputNumber min={1} max={65535} style={{ width: '100%' }} disabled={accessMode !== 'http'} />
          </Form.Item>
          <Form.Item label="入口根路径（可选）" name="access_path">
            <Input placeholder="例如 /code" />
          </Form.Item>
        </div>

        <div className="form-grid">
          <Form.Item label="工作区挂载点" name="mount_path">
            <Input placeholder="/workspace（code-server 可填 /home/coder/project）" />
          </Form.Item>
          <Form.Item label="就绪探测路径（http，默认 /）" name="probe_path">
            <Input placeholder="/healthz" />
          </Form.Item>
        </div>

        <div className="form-grid">
          <Form.Item label="启动命令（JSON 数组，可空）" name="command">
            <Input placeholder='["--auth","none"]' />
          </Form.Item>
          <Form.Item label="环境变量（JSON 对象，可空）" name="env">
            <Input placeholder='{"KEY":"value"}' />
          </Form.Item>
        </div>

        <div className="form-grid">
          <Form.Item label="就绪探测超时（秒）" name="probe_timeout_seconds">
            <InputNumber min={5} max={600} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="重置策略" name="allow_reset" valuePropName="checked">
            <Checkbox>允许重置（预留）</Checkbox>
          </Form.Item>
        </div>

        <Form.Item label="备注（可选）" name="notes">
          <Input maxLength={300} />
        </Form.Item>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? '创建中…' : '创建版本'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* 授权平台                                                            */
/* ------------------------------------------------------------------ */

function AuthorizeModal({
  template,
  platforms,
  onClose,
  onDone,
}: {
  template: TemplateOut;
  platforms: PlatformOut[];
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [checked, setChecked] = useState<string[]>(template.authorized_platform_ids || []);
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    try {
      const before = new Set(template.authorized_platform_ids || []);
      const next = new Set(checked);
      const tasks: Array<Promise<unknown>> = [];
      for (const pid of next) {
        if (!before.has(pid)) tasks.push(api.post(`/templates/${encodeURIComponent(template.id)}/authorize`, { platform_id: pid }));
      }
      for (const pid of before) {
        if (!next.has(pid)) tasks.push(api.del(`/templates/${encodeURIComponent(template.id)}/authorize/${encodeURIComponent(pid)}`));
      }
      await Promise.all(tasks);
      message.success('已保存模板授权');
      onDone();
    } catch (e) {
      message.error((e as Error).message || '保存授权失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open title={`授权平台 · ${template.code}`} onCancel={onClose} footer={null} width={480}>
      {platforms.length === 0 ? (
        <Empty title="还没有接入平台" hint="先到「平台接入」登记平台，再回来授权模板。" />
      ) : (
        <>
          <p className="hint" style={{ marginTop: 0 }}>
            只有被授权的平台才能用此模板创建会话；收回授权会阻止新建、再次启动、重启与新签入口。
          </p>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, margin: '12px 0 16px' }}>
            {platforms.map((p) => (
              <label key={p.id} style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
                <Checkbox
                  checked={checked.includes(p.id)}
                  onChange={(e) => {
                    setChecked((prev) => (e.target.checked ? [...prev, p.id] : prev.filter((x) => x !== p.id)));
                  }}
                />
                <span className="mono">{p.code}</span>
                <span className="muted">{p.name}</span>
                <Chip tone={p.status === 'active' ? 'ok' : ''}>{p.status === 'active' ? '启用' : '禁用'}</Chip>
              </label>
            ))}
          </div>
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button className="btn" type="button" onClick={onClose}>
              取消
            </button>
            <button className="btn btn--primary" type="button" onClick={submit} disabled={busy}>
              {busy ? '保存中…' : '保存授权'}
            </button>
          </div>
        </>
      )}
    </Modal>
  );
}
