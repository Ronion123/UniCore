import { useEffect, useRef, useState } from 'react';
import { App as AntdApp, Checkbox, Form, Input, Modal, Select } from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { RegistryArtifact, RegistryItem } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { fmtTime } from '../utils/format';
import type { Tone } from '../utils/format';

function healthInfo(r: RegistryItem): { label: string; tone: Tone; detail: string } {
  const h = r.health || {};
  const stale = !h.checked_at || Date.now() - Date.parse(h.checked_at) > 180000;
  const detail = h.error || (h.checked_at ? `检查于 ${fmtTime(h.checked_at)}` : '');
  if (r.status !== 'active') return { label: '已停用', tone: '', detail };
  if (stale) return { label: '待检查', tone: '', detail };
  if (h.alert) return { label: '告警', tone: 'bad', detail };
  if (!h.ok) return { label: '检查失败', tone: 'bad', detail };
  if (h.node === 'ok') return { label: h.cached ? '节点已缓存' : '节点可读取清单', tone: 'ok', detail };
  return { label: '仓库可访问', tone: 'ok', detail };
}

export default function RegistriesPage() {
  const { message, modal } = AntdApp.useApp();
  const state = useAsync<{ items: RegistryItem[] }>(() => api.get('/registries'), []);
  const [editReg, setEditReg] = useState<RegistryItem | null | undefined>(undefined);
  const [browseReg, setBrowseReg] = useState<RegistryItem | null>(null);
  const registries = state.data?.items || [];
  const harborUrl = registries.find((r) => r.type === 'harbor' && r.endpoint)?.endpoint || '';

  async function verify(r: RegistryItem) {
    try {
      const d = await api.post<{ ok: boolean; repositories?: number; error?: string }>(
        `/registries/${encodeURIComponent(r.id)}/verify`,
      );
      state.reload(true);
      if (d.ok) message.success(`仓库可用 · ${d.repositories ?? 0} 个仓库`);
      else message.error(d.error || '验证失败');
    } catch (e) {
      message.error((e as Error).message || '验证失败');
    }
  }

  async function toggleDefault(r: RegistryItem) {
    try {
      const path = `/registries/${encodeURIComponent(r.id)}/workshop-default`;
      if (r.workshop_default) await api.del(path); else await api.post(path);
      message.success(r.workshop_default ? '已取消默认，新环境将沿用基础镜像仓库' : '已设为新环境默认保存仓库');
      state.reload();
    } catch (e) { message.error((e as Error).message); }
  }

  function remove(r: RegistryItem) {
    modal.confirm({
      title: '删除镜像仓库',
      content: `删除镜像仓库 ${r.name}（${r.code}）？被镜像版本引用的仓库无法删除。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/registries/${encodeURIComponent(r.id)}`);
          message.success('已删除仓库 ' + r.name);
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
        title="镜像配置"
        subtitle="管理镜像仓库连接、凭证和健康状态。镜像与版本可在「镜像列表」中查看。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            {harborUrl ? (
              <a className="btn btn--sm" href={harborUrl} target="_blank" rel="noopener noreferrer">
                打开 Harbor ↗
              </a>
            ) : null}
            <button className="btn btn--primary" type="button" onClick={() => setEditReg(null)}>
              <PlusOutlined /> 接入仓库
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && registries.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有镜像仓库"
            hint="接入 Docker Registry v2 或 Harbor 后，可以浏览仓库、按摘要导入镜像版本并预热到节点。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => setEditReg(null)}>
                接入仓库
              </button>
            }
          />
        </div>
      ) : null}

      {registries.map((r) => {
        const hi = healthInfo(r);
        const h = r.health || {};
        const sample = h.sample || [];
        return (
          <div className="panel" key={r.id}>
            <div className="tpl-hd">
              <h2>{r.name}</h2>
              <span className="code">{r.code}</span>
              <Chip tone={hi.tone} dot>
                {hi.label}
              </Chip>
              {r.workshop_default ? <Chip tone="info">工坊默认保存</Chip> : null}
              <span className="actions">
                {r.type === 'harbor' ? (
                  <a className="btn btn--sm" href={r.endpoint} target="_blank" rel="noopener noreferrer">
                    Harbor ↗
                  </a>
                ) : null}
                <button className="btn btn--sm" type="button" onClick={() => verify(r)}>
                  测试
                </button>
                {r.type === 'harbor' && r.status === 'active' ? <button className="btn btn--sm" type="button" onClick={() => toggleDefault(r)}>
                  {r.workshop_default ? '取消默认' : '设为工坊默认'}
                </button> : null}
                <button className="btn btn--sm" type="button" onClick={() => setBrowseReg(r)}>
                  浏览
                </button>
                <button className="btn btn--sm" type="button" onClick={() => setEditReg(r)}>
                  编辑
                </button>
                <button className="btn btn--sm btn--danger" type="button" onClick={() => remove(r)}>
                  删除
                </button>
              </span>
            </div>

            <div className="reg-meta">
              <div>
                <div className="k">类型</div>
                <div className="v mono">
                  {r.type}
                  {r.project ? ` / ${r.project}` : ''}
                </div>
              </div>
              <div>
                <div className="k">地址</div>
                <div className="v mono">
                  {r.endpoint}
                  {r.insecure ? '（HTTP）' : ''}
                </div>
              </div>
              <div>
                <div className="k">账号 / 凭据</div>
                <div className="v mono">
                  {r.username || '—'}
                  {r.configured ? ' · 已配置' : ''}
                </div>
              </div>
            </div>

            <div className="health-band">
              <span>
                健康检查：<b>{hi.tone === 'ok' ? '通过' : hi.tone === 'bad' ? '异常' : '待检查'}</b>
              </span>
              {h.project_access ? <span>项目访问 ✓</span> : null}
              {h.node ? <span>节点 {h.node === 'ok' ? (h.cached ? '已缓存' : '可读取清单') : h.node}</span> : null}
              {h.successes !== undefined ? (
                <span>
                  成功 <b>{h.successes}</b>
                </span>
              ) : null}
              {h.failures !== undefined ? (
                <span>
                  失败 <b>{h.failures}</b>
                </span>
              ) : null}
              {h.repositories !== undefined ? (
                <span>
                  仓库 <b>{h.repositories}</b>
                </span>
              ) : null}
              <span className="muted">{hi.detail}</span>
            </div>

            {sample.length ? (
              <div className="panel__bd">
                <div className="muted" style={{ fontSize: 12.5, marginBottom: 8 }}>
                  仓库路径（示例）
                </div>
                <div className="repo-chips">
                  {sample.slice(0, 10).map((name) => (
                    <Chip key={name} mono>
                      {name}
                    </Chip>
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        );
      })}

      {editReg !== undefined ? (
        <RegistryModal
          registry={editReg}
          onClose={() => setEditReg(undefined)}
          onDone={() => {
            setEditReg(undefined);
            state.reload();
          }}
        />
      ) : null}

      {browseReg ? (
        <BrowseModal
          registry={browseReg}
          onClose={() => setBrowseReg(null)}
          onDone={() => {
            setBrowseReg(null);
            state.reload();
          }}
        />
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ */
/* 接入 / 编辑仓库                                                     */
/* ------------------------------------------------------------------ */

interface RegistryForm {
  code: string;
  name: string;
  type: string;
  endpoint: string;
  project?: string;
  username?: string;
  password?: string;
  insecure?: boolean;
  status?: string;
}

function RegistryModal({
  registry,
  onClose,
  onDone,
}: {
  registry: RegistryItem | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<RegistryForm>();
  const [busy, setBusy] = useState(false);
  const type = Form.useWatch('type', form);

  useEffect(() => {
    form.setFieldsValue({
      code: registry?.code || '',
      name: registry?.name || '',
      type: registry?.type || 'harbor',
      endpoint: registry?.endpoint || '',
      project: registry?.project || '',
      username: registry?.username || '',
      password: '',
      insecure: registry?.insecure ?? false,
      status: registry?.status || 'active',
    });
  }, [registry, form]);

  async function submit() {
    try {
      const v = await form.validateFields();
      if (v.type === 'harbor') {
        if (!v.project?.trim() || !v.username?.trim()) {
          message.error('Harbor 需要填写项目和 Robot 账户');
          return;
        }
        if (v.insecure || !v.endpoint.startsWith('https://')) {
          message.error('Harbor 要求启用证书验证的 HTTPS 地址');
          return;
        }
      }
      const body: Record<string, unknown> = {
        code: v.code.trim(),
        name: v.name.trim(),
        type: v.type,
        endpoint: v.endpoint.trim(),
        project: v.type === 'harbor' ? v.project?.trim() || null : null,
        username: v.username?.trim() || null,
        insecure: !!v.insecure,
      };
      if (v.password) body.password = v.password;
      if (registry) body.status = v.status || 'active';
      setBusy(true);
      if (registry) await api.patch(`/registries/${encodeURIComponent(registry.id)}`, body);
      else await api.post('/registries', body);
      message.success(registry ? '已保存仓库' : '已接入仓库');
      onDone();
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error((e as Error).message || '保存失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal
      open
      title={registry ? '编辑镜像仓库' : '接入镜像仓库'}
      onCancel={onClose}
      footer={null}
      destroyOnClose
      width={620}
    >
      <p className="hint" style={{ marginTop: 0 }}>
        支持 Docker Registry v2 与 Harbor（同名 /v2/ 端点）。endpoint 必须是节点可解析的地址；HTTP 仓库需勾选「不安全」。
      </p>
      <Form form={form} layout="vertical" onFinish={submit}>
        <div className="form-grid">
          <Form.Item
            label="标识 code"
            name="code"
            rules={[{ required: true, message: '请填写 code' }, { min: 2, message: '至少 2 个字符' }]}
          >
            <Input placeholder="harbor-local" maxLength={40} />
          </Form.Item>
          <Form.Item label="名称" name="name" rules={[{ required: true, message: '请填写名称' }]}>
            <Input placeholder="Harbor 私有认证仓库" maxLength={120} />
          </Form.Item>
        </div>
        <div className="form-grid">
          <Form.Item label="类型" name="type">
            <Select
              options={[
                { value: 'harbor', label: 'harbor（Harbor API + Registry v2）' },
                { value: 'docker', label: 'docker（registry:2）' },
                { value: 'oci', label: 'oci' },
              ]}
            />
          </Form.Item>
          <Form.Item
            label="地址 endpoint"
            name="endpoint"
            rules={[{ required: true, message: '请填写地址' }]}
          >
            <Input placeholder="https://192.168.22.244" />
          </Form.Item>
        </div>
        {type === 'harbor' ? (
          <Form.Item label="Harbor 私有项目" name="project">
            <Input placeholder="base-images" maxLength={100} />
          </Form.Item>
        ) : null}
        <div className="form-grid">
          <Form.Item label="用户名（可空）" name="username">
            <Input placeholder="robot$base-images+unicore-reader" maxLength={120} autoComplete="off" />
          </Form.Item>
          <Form.Item label="密码 / token（可空；编辑时留空表示不变）" name="password">
            <Input.Password placeholder="Robot token" autoComplete="new-password" />
          </Form.Item>
        </div>
        <div className="form-grid">
          <Form.Item label="传输安全" name="insecure" valuePropName="checked">
            <Checkbox>不安全（HTTP，跳过 TLS 校验；仅限内网调试）</Checkbox>
          </Form.Item>
          {registry ? (
            <Form.Item label="状态" name="status">
              <Select
                options={[
                  { value: 'active', label: '启用' },
                  { value: 'disabled', label: '停用（阻止新建、预热、启动、重启）' },
                ]}
              />
            </Form.Item>
          ) : null}
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? '保存中…' : '保存'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* 浏览仓库与导入                                                      */
/* ------------------------------------------------------------------ */

function BrowseModal({
  registry,
  onClose,
  onDone,
}: {
  registry: RegistryItem;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [repo, setRepo] = useState('');
  const [repos, setRepos] = useState<string[]>([]);
  const [artifacts, setArtifacts] = useState<RegistryArtifact[]>([]);
  const [tags, setTags] = useState<string[]>([]);
  const [pick, setPick] = useState<{ repo: string; tag: string; digest?: string } | null>(null);
  const [version, setVersion] = useState('');
  const [imageName, setImageName] = useState('');
  const [busy, setBusy] = useState(false);
  const [loadingList, setLoadingList] = useState(false);
  const [error, setError] = useState('');
  const firstLoaded = useRef(false);

  const isHarbor = registry.type === 'harbor';

  async function loadArtifacts(target: string) {
    const r = target.trim();
    if (!r) {
      setError('请填写仓库路径');
      return;
    }
    setLoadingList(true);
    setError('');
    setPick(null);
    try {
      if (isHarbor) {
        const items = await api.get<RegistryArtifact[]>(
          `/registries/${encodeURIComponent(registry.id)}/artifacts`,
          { repository: r },
        );
        setArtifacts(Array.isArray(items) ? items : []);
        setTags([]);
      } else {
        const d = await api.get<{ tags: string[] }>(`/registries/${encodeURIComponent(registry.id)}/tags`, {
          repository: r,
        });
        setTags(d.tags || []);
        setArtifacts([]);
      }
    } catch (e) {
      setError((e as Error).message || '列出失败');
      setArtifacts([]);
      setTags([]);
    } finally {
      setLoadingList(false);
    }
  }

  useEffect(() => {
    if (!isHarbor || firstLoaded.current) return;
    firstLoaded.current = true;
    api
      .get<{ repositories: string[] }>(`/registries/${encodeURIComponent(registry.id)}/repositories`)
      .then((d) => {
        const list = d.repositories || [];
        setRepos(list);
        if (list.length === 1) {
          setRepo(list[0]);
          void loadArtifacts(list[0]);
        }
      })
      .catch((e: Error) => setError(e.message));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function doImport() {
    const r = repo.trim();
    if (!r) {
      setError('请填写仓库路径');
      return;
    }
    if (isHarbor) {
      if (!pick || pick.repo !== r || !pick.tag) {
        setError('请先从制品列表中选择一个版本');
        return;
      }
    } else if (!pick || pick.repo !== r) {
      setError('请先选择一个 tag');
      return;
    }
    const body = {
      repository: r,
      tag: pick.tag,
      expected_digest: pick.digest || undefined,
      version: version.trim() || null,
      image_name: imageName.trim() || null,
    };
    setBusy(true);
    setError('');
    try {
      const d = await api.post<{ reused?: boolean; digest?: string }>(
        `/registries/${encodeURIComponent(registry.id)}/import`,
        body,
      );
      message.success(d.reused ? '已存在（按 digest 幂等）' : '已导入为草稿镜像版本');
      onDone();
    } catch (e) {
      setError((e as Error).message || '导入失败');
    } finally {
      setBusy(false);
    }
  }

  function selectArtifact(a: RegistryArtifact, tag: string) {
    setPick({ repo: repo.trim(), tag, digest: a.digest });
    setVersion((prev) => prev || '');
  }

  return (
    <Modal
      open
      title={`浏览仓库 · ${registry.name}`}
      onCancel={onClose}
      footer={null}
      width={680}
      destroyOnClose
    >
      <p className="hint" style={{ marginTop: 0 }}>
        {registry.name} · <span className="mono">{registry.endpoint}</span>
      </p>

      <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
        <Input
          value={repo}
          onChange={(e) => setRepo(e.target.value)}
          placeholder="仓库路径，例如 base-images/code-server"
          list={isHarbor ? 'uc-repo-options' : undefined}
          onPressEnter={() => loadArtifacts(repo)}
        />
        {isHarbor ? (
          <datalist id="uc-repo-options">
            {repos.map((r) => (
              <option key={r} value={r} />
            ))}
          </datalist>
        ) : null}
        <button className="btn" type="button" onClick={() => loadArtifacts(repo)} disabled={loadingList}>
          {loadingList ? '列出中…' : '列出标签'}
        </button>
      </div>

      {error ? <div className="uc-alert">{error}</div> : null}

      <div style={{ maxHeight: 300, overflow: 'auto', margin: '6px 0 10px' }}>
        {loadingList ? <LoadingBlock text="读取制品列表…" /> : null}
        {isHarbor && !loadingList && artifacts.length === 0 ? (
          <div className="muted" style={{ fontSize: 12.5 }}>
            输入仓库路径后点「列出标签」查看制品。
          </div>
        ) : null}
        {isHarbor
          ? artifacts.map((a) =>
              (a.tags.length ? a.tags : [a.digest]).map((tag) => {
                const picked = pick && pick.repo === repo.trim() && pick.tag === tag && pick.digest === a.digest;
                return (
                  <div
                    key={`${a.digest}-${tag}`}
                    className={`artifact-item${picked ? ' is-picked' : ''}`}
                    role="button"
                    tabIndex={0}
                    onClick={() => selectArtifact(a, tag)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') selectArtifact(a, tag);
                    }}
                  >
                    <Chip tone="info" mono>
                      {tag}
                    </Chip>
                    <span className="digest">{a.digest}</span>
                    <button
                      className="btn btn--sm"
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        selectArtifact(a, tag);
                      }}
                    >
                      选择
                    </button>
                  </div>
                );
              }),
            )
          : tags.map((t) => {
              const picked = pick && pick.repo === repo.trim() && pick.tag === t;
              return (
                <button
                  key={t}
                  type="button"
                  className={`btn btn--sm${picked ? ' btn--primary' : ''}`}
                  style={{ margin: '0 6px 6px 0' }}
                  onClick={() => setPick({ repo: repo.trim(), tag: t })}
                >
                  {t}
                </button>
              );
            })}
      </div>

      <div className="form-grid">
        <div className="uc-field">
          <label className="muted" style={{ fontSize: 12.5 }}>
            已选
          </label>
          <div style={{ marginTop: 4, minHeight: 22 }}>
            {pick ? (
              <span className="mono">
                {pick.tag} · {pick.digest ? pick.digest.slice(0, 19) + '…' : 'tag'}
              </span>
            ) : (
              <span className="muted">未选择</span>
            )}
          </div>
        </div>
        <div />
        <div>
          <label className="muted" style={{ fontSize: 12.5 }}>
            版本号（标签复用时需另填）
          </label>
          <Input value={version} onChange={(e) => setVersion(e.target.value)} maxLength={40} placeholder="可选" />
        </div>
        <div>
          <label className="muted" style={{ fontSize: 12.5 }}>
            镜像名（可选）
          </label>
          <Input value={imageName} onChange={(e) => setImageName(e.target.value)} placeholder="默认用仓库最后一段" />
        </div>
      </div>

      <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
        <button className="btn" type="button" onClick={onClose}>
          关闭
        </button>
        <button className="btn btn--primary" type="button" onClick={doImport} disabled={busy}>
          {busy ? '导入中…' : '导入为镜像版本'}
        </button>
      </div>
    </Modal>
  );
}
