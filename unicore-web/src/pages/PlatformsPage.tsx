import { useEffect, useState } from 'react';
import { App as AntdApp, Form, Input, InputNumber, Modal, Select, Spin } from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { PlatformCredential, PlatformDetail, PlatformOut, PlatformQuota } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { fmtTime } from '../utils/format';

interface PlatformRow {
  platform: PlatformOut;
  detail: PlatformDetail | null;
}

const EMPTY_QUOTA: PlatformQuota = { max_sessions: 100, max_desktops: 50, max_headless: 100, max_cpu: 0, max_memory_mb: 0 };

export default function PlatformsPage() {
  const { message } = AntdApp.useApp();
  const state = useAsync<PlatformRow[]>(async () => {
    const d = await api.get<{ items: PlatformOut[] }>('/platforms');
    return Promise.all(
      (d.items || []).map(async (p) => {
        try {
          const detail = await api.get<PlatformDetail>(`/platforms/${encodeURIComponent(p.id)}`);
          return { platform: p, detail };
        } catch {
          return { platform: p, detail: null };
        }
      }),
    );
  }, []);
  const [newOpen, setNewOpen] = useState(false);
  const [manageId, setManageId] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ title: string; value: string; tip: string } | null>(null);

  const rows = state.data || [];

  return (
    <>
      <PageHead
        title="平台接入"
        subtitle="业务平台通过 RS256 JWT 调用 /api/v1。可在此接入平台、登记/吊销验签公钥、设置配额、轮换回调密钥。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button className="btn btn--primary" type="button" onClick={() => setNewOpen(true)}>
              <PlusOutlined /> 接入平台
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && rows.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有接入平台"
            hint="点「接入平台」登记平台与回调地址，再登记平台的 RS256 公钥。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => setNewOpen(true)}>
                接入平台
              </button>
            }
          />
        </div>
      ) : null}

      {rows.length ? (
        <div className="panel">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>平台</th>
                  <th>状态</th>
                  <th>回调地址</th>
                  <th>验签公钥</th>
                  <th>配额</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map(({ platform: p, detail: d }) => {
                  const q = d?.quota;
                  const activeCreds = (d?.credentials || []).filter((c) => c.status === 'active').length;
                  return (
                    <tr key={p.id}>
                      <td>
                        <div className="name">
                          <b>{p.code}</b>
                          <small>{p.name}</small>
                        </div>
                      </td>
                      <td>
                        <Chip tone={p.status === 'active' ? 'ok' : ''}>{p.status === 'active' ? '启用' : '禁用'}</Chip>
                      </td>
                      <td>
                        <span className="mono">{p.callback_url || '未配置'}</span>
                      </td>
                      <td>
                        <span className="mono">{activeCreds} 个公钥</span>
                      </td>
                      <td>
                        <span className="mono">
                          {q
                            ? `并发 ${q.max_sessions} · 桌面 ${q.max_desktops} · 无头 ${q.max_headless}`
                            : '默认配额'}
                        </span>
                      </td>
                      <td className="act">
                        <button className="btn btn--sm" type="button" onClick={() => setManageId(p.id)}>
                          管理
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {newOpen ? (
        <NewPlatformModal
          onClose={() => setNewOpen(false)}
          onCreated={(code, secretValue) => {
            setNewOpen(false);
            state.reload();
            setSecret({
              title: '已接入平台 · 回调签名密钥',
              value: secretValue,
              tip: `平台 ${code} 的回调签名密钥，仅此一次展示。请立即保存；后续可在平台管理里轮换。`,
            });
          }}
        />
      ) : null}

      {manageId ? (
        <PlatformDetailModal
          platformId={manageId}
          onClose={() => setManageId(null)}
          onChanged={() => state.reload()}
          onSecret={(s) => setSecret(s)}
        />
      ) : null}

      {secret ? (
        <SecretModal title={secret.title} value={secret.value} tip={secret.tip} onClose={() => setSecret(null)} />
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ */

function SecretModal({
  title,
  value,
  tip,
  onClose,
}: {
  title: string;
  value: string;
  tip: string;
  onClose: () => void;
}) {
  const { message } = AntdApp.useApp();
  return (
    <Modal
      open
      title={title}
      onCancel={onClose}
      footer={
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button
            className="btn"
            type="button"
            onClick={() => {
              if (navigator.clipboard) {
                void navigator.clipboard.writeText(value).then(
                  () => message.success('已复制'),
                  () => message.warning('复制失败，请手动选择文本复制'),
                );
              }
            }}
          >
            复制
          </button>
          <button className="btn btn--primary" type="button" onClick={onClose}>
            我已保存
          </button>
        </div>
      }
      width={560}
    >
      <p className="hint" style={{ marginTop: 0 }}>
        {tip}
      </p>
      <div className="secret-box">{value}</div>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */

function NewPlatformModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (code: string, secret: string) => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<{ code: string; name: string; callback_url?: string }>();
  const [busy, setBusy] = useState(false);

  async function submit() {
    try {
      const v = await form.validateFields();
      setBusy(true);
      const res = await api.post<{ webhook_secret?: string }>('/platforms', {
        code: v.code.trim().toLowerCase(),
        name: v.name.trim(),
        callback_url: v.callback_url?.trim() || null,
      });
      onCreated(v.code.trim().toLowerCase(), res.webhook_secret || '');
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error((e as Error).message || '接入失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open title="接入平台" onCancel={onClose} footer={null} destroyOnClose width={520}>
      <Form form={form} layout="vertical" onFinish={submit}>
        <Form.Item
          label="平台 code"
          name="code"
          rules={[{ required: true, message: '请填写平台 code' }]}
        >
          <Input placeholder="例如 teachos" maxLength={40} />
        </Form.Item>
        <Form.Item label="平台名称" name="name" rules={[{ required: true, message: '请填写平台名称' }]}>
          <Input placeholder="例如 TeachOS 教学平台" maxLength={120} />
        </Form.Item>
        <Form.Item label="回调地址（留空 = 不推回调）" name="callback_url">
          <Input placeholder="https://platform.example.com/unicore/webhook" maxLength={500} />
        </Form.Item>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? '接入中…' : '接入平台'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */

function PlatformDetailModal({
  platformId,
  onClose,
  onChanged,
  onSecret,
}: {
  platformId: string;
  onClose: () => void;
  onChanged: () => void;
  onSecret: (s: { title: string; value: string; tip: string }) => void;
}) {
  const { message, modal } = AntdApp.useApp();
  const [detail, setDetail] = useState<PlatformDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [err, setErr] = useState('');
  const [name, setName] = useState('');
  const [status, setStatus] = useState('active');
  const [callback, setCallback] = useState('');
  const [kid, setKid] = useState('');
  const [pem, setPem] = useState('');
  const [quota, setQuota] = useState<PlatformQuota>(EMPTY_QUOTA);
  const [busy, setBusy] = useState('');

  async function load() {
    setLoading(true);
    try {
      const d = await api.get<PlatformDetail>(`/platforms/${encodeURIComponent(platformId)}`);
      setDetail(d);
      setName(d.platform.name);
      setStatus(d.platform.status);
      setCallback(d.platform.callback_url || '');
      setQuota({ ...EMPTY_QUOTA, ...(d.quota || {}) });
      setErr('');
    } catch (e) {
      setErr((e as Error).message || '加载失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [platformId]);

  async function saveBasic() {
    if (!name.trim()) {
      message.warning('名称不能为空');
      return;
    }
    setBusy('basic');
    try {
      await api.patch(`/platforms/${encodeURIComponent(platformId)}`, {
        name: name.trim(),
        callback_url: callback.trim(),
        status,
      });
      message.success('已保存基本信息');
      await load();
      onChanged();
    } catch (e) {
      message.error((e as Error).message || '保存失败');
    } finally {
      setBusy('');
    }
  }

  async function addCred() {
    if (!kid.trim() || !pem.trim()) {
      message.warning('请填写 kid 与公钥 PEM');
      return;
    }
    setBusy('cred');
    try {
      await api.post(`/platforms/${encodeURIComponent(platformId)}/credentials`, {
        kid: kid.trim(),
        public_key_pem: pem.trim(),
      });
      message.success('已登记公钥 ' + kid.trim());
      setKid('');
      setPem('');
      await load();
      onChanged();
    } catch (e) {
      message.error((e as Error).message || '登记失败');
    } finally {
      setBusy('');
    }
  }

  function revokeCred(c: PlatformCredential) {
    modal.confirm({
      title: '吊销验签公钥',
      content: `吊销 kid = ${c.kid} 的公钥？平台需改用新 kid 签名。`,
      okText: '吊销',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.post(`/platforms/${encodeURIComponent(platformId)}/credentials/${encodeURIComponent(c.id)}/revoke`);
          message.success('已吊销公钥 ' + c.kid);
          await load();
          onChanged();
        } catch (e) {
          message.error((e as Error).message || '吊销失败');
        }
      },
    });
  }

  async function saveQuota() {
    setBusy('quota');
    try {
      await api.put(`/platforms/${encodeURIComponent(platformId)}/quota`, quota);
      message.success('已保存配额');
      await load();
      onChanged();
    } catch (e) {
      message.error((e as Error).message || '保存失败');
    } finally {
      setBusy('');
    }
  }

  async function rotateSecret() {
    setBusy('rotate');
    try {
      const res = await api.post<{ webhook_secret?: string }>(
        `/platforms/${encodeURIComponent(platformId)}/webhook-secret:rotate`,
      );
      message.success('已轮换回调密钥');
      onSecret({
        title: '回调签名密钥（已轮换）',
        value: res.webhook_secret || '',
        tip: '旧密钥立即失效。请立即保存新密钥，并同步更新业务后端验签配置。',
      });
      await load();
      onChanged();
    } catch (e) {
      message.error((e as Error).message || '轮换失败');
    } finally {
      setBusy('');
    }
  }

  function removePlatform() {
    modal.confirm({
      title: '删除平台',
      content: '删除平台接入配置（公钥、配额、模板授权、回调队列）。已有会话保留但不再关联平台；此操作不可恢复。',
      okText: '删除平台',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/platforms/${encodeURIComponent(platformId)}`);
          message.success('已删除平台');
          onChanged();
          onClose();
        } catch (e) {
          message.error((e as Error).message || '删除失败');
        }
      },
    });
  }

  const p = detail?.platform;
  const creds = detail?.credentials || [];

  return (
    <Modal
      open
      title={p ? `平台管理 · ${p.code}` : '平台管理'}
      onCancel={onClose}
      footer={null}
      width={760}
      destroyOnClose
    >
      {loading && !detail ? <LoadingBlock text="加载平台详情…" /> : null}
      {err ? <div className="uc-alert">{err}</div> : null}
      {detail && p ? (
        <>
          <p className="hint" style={{ marginTop: 0 }}>
            {p.name} · 平台 ID <span className="mono">{p.id}</span>
          </p>

          <h4 style={{ margin: '12px 0 10px', fontSize: 14 }}>基本信息</h4>
          <div className="form-grid">
            <div>
              <label className="muted" style={{ fontSize: 12.5 }}>
                名称
              </label>
              <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
            </div>
            <div>
              <label className="muted" style={{ fontSize: 12.5 }}>
                状态
              </label>
              <Select
                style={{ width: '100%' }}
                value={status}
                onChange={setStatus}
                options={[
                  { value: 'active', label: '启用' },
                  { value: 'disabled', label: '禁用' },
                ]}
              />
            </div>
          </div>
          <div style={{ marginTop: 10 }}>
            <label className="muted" style={{ fontSize: 12.5 }}>
              回调地址（留空 = 不推回调）
            </label>
            <Input value={callback} onChange={(e) => setCallback(e.target.value)} maxLength={500} placeholder="https://platform.example.com/unicore/webhook" />
          </div>
          <div style={{ marginTop: 10 }}>
            <button className="btn btn--primary btn--sm" type="button" onClick={saveBasic} disabled={busy === 'basic'}>
              {busy === 'basic' ? '保存中…' : '保存基本信息'}
            </button>
          </div>

          <div className="modal-section">
            <h4>验签公钥（RS256）</h4>
            {creds.length ? (
              creds.map((c) => (
                <div className="cred-row" key={c.id}>
                  <span className="mono">{c.kid}</span>
                  <Chip tone={c.status === 'active' ? 'ok' : ''}>
                    {c.status === 'active' ? '启用' : '已吊销'}
                  </Chip>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {fmtTime(c.created_at)}
                  </span>
                  <span className="spacer" />
                  {c.status === 'active' ? (
                    <button className="btn btn--sm btn--danger" type="button" onClick={() => revokeCred(c)}>
                      吊销
                    </button>
                  ) : null}
                </div>
              ))
            ) : (
              <p className="hint" style={{ marginTop: 0 }}>
                还没有登记公钥；登记后平台才能用 JWT 调用 /api/v1。
              </p>
            )}
            <div className="form-grid" style={{ marginTop: 10 }}>
              <div>
                <label className="muted" style={{ fontSize: 12.5 }}>
                  kid
                </label>
                <Input value={kid} onChange={(e) => setKid(e.target.value)} placeholder="teachos-2026" />
              </div>
            </div>
            <div style={{ marginTop: 8 }}>
              <label className="muted" style={{ fontSize: 12.5 }}>
                公钥 PEM（-----BEGIN PUBLIC KEY-----）
              </label>
              <Input.TextArea
                rows={4}
                value={pem}
                onChange={(e) => setPem(e.target.value)}
                placeholder={'-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----'}
                style={{ fontFamily: 'var(--uc-font-mono)', fontSize: 12 }}
              />
            </div>
            <div style={{ marginTop: 8 }}>
              <button className="btn btn--primary btn--sm" type="button" onClick={addCred} disabled={busy === 'cred'}>
                {busy === 'cred' ? '登记中…' : '登记公钥'}
              </button>
            </div>
          </div>

          <div className="modal-section">
            <h4>平台配额</h4>
            <div className="form-grid form-grid--3">
              <div>
                <label className="muted" style={{ fontSize: 12.5 }}>
                  最大并发会话
                </label>
                <InputNumber
                  min={0}
                  style={{ width: '100%' }}
                  value={quota.max_sessions}
                  onChange={(v) => setQuota((q) => ({ ...q, max_sessions: Number(v) || 0 }))}
                />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12.5 }}>
                  最大桌面并发
                </label>
                <InputNumber
                  min={0}
                  style={{ width: '100%' }}
                  value={quota.max_desktops}
                  onChange={(v) => setQuota((q) => ({ ...q, max_desktops: Number(v) || 0 }))}
                />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12.5 }}>
                  最大无头并发
                </label>
                <InputNumber
                  min={0}
                  style={{ width: '100%' }}
                  value={quota.max_headless}
                  onChange={(v) => setQuota((q) => ({ ...q, max_headless: Number(v) || 0 }))}
                />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12.5 }}>
                  CPU 上限（核，0=不限）
                </label>
                <InputNumber
                  min={0}
                  style={{ width: '100%' }}
                  value={quota.max_cpu}
                  onChange={(v) => setQuota((q) => ({ ...q, max_cpu: Number(v) || 0 }))}
                />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12.5 }}>
                  内存上限（MB，0=不限）
                </label>
                <InputNumber
                  min={0}
                  style={{ width: '100%' }}
                  value={quota.max_memory_mb}
                  onChange={(v) => setQuota((q) => ({ ...q, max_memory_mb: Number(v) || 0 }))}
                />
              </div>
              <div style={{ display: 'flex', alignItems: 'flex-end' }}>
                <button className="btn btn--primary btn--sm" type="button" onClick={saveQuota} disabled={busy === 'quota'}>
                  {busy === 'quota' ? '保存中…' : '保存配额'}
                </button>
              </div>
            </div>
          </div>

          <div className="modal-section">
            <h4>回调密钥</h4>
            <p className="hint" style={{ marginTop: 0, marginBottom: 10 }}>
              当前密钥仅在创建/轮换时展示一次；轮换后旧密钥立即失效，平台需同步更新验签配置。
            </p>
            <div className="action-row">
              <button className="btn btn--sm" type="button" onClick={rotateSecret} disabled={busy === 'rotate'}>
                {busy === 'rotate' ? '轮换中…' : '轮换回调密钥'}
              </button>
              <button className="btn btn--sm btn--danger" type="button" onClick={removePlatform}>
                删除平台
              </button>
            </div>
          </div>
        </>
      ) : null}
      {loading && detail ? (
        <div style={{ position: 'absolute', top: 8, right: 40 }}>
          <Spin size="small" />
        </div>
      ) : null}
    </Modal>
  );
}
