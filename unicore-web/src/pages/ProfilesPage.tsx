import { useEffect, useState } from 'react';
import { App as AntdApp, Checkbox, Form, Input, InputNumber, Modal } from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { ResourceProfile } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';

interface ProfileForm {
  name: string;
  description?: string;
  cpu: number;
  memory_mb: number;
  sort_order: number;
  enabled: boolean;
  is_default: boolean;
}

export default function ProfilesPage() {
  const { message, modal } = AntdApp.useApp();
  const state = useAsync<{ items: ResourceProfile[] }>(() => api.get('/resource-profiles'), []);
  const [editing, setEditing] = useState<ResourceProfile | null | undefined>(undefined);
  const profiles = state.data?.items || [];

  function setDefault(p: ResourceProfile) {
    api
      .patch(`/resource-profiles/${encodeURIComponent(p.id)}`, { is_default: true })
      .then(() => {
        message.success(`已设为默认规格：${p.name}`);
        state.reload();
      })
      .catch((e: Error) => message.error(e.message || '设置失败'));
  }

  function remove(p: ResourceProfile) {
    modal.confirm({
      title: '删除资源规格',
      content: `删除规格 ${p.name} 后，新建会话将不能再选它；已创建的会话不受影响。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/resource-profiles/${encodeURIComponent(p.id)}`);
          message.success('已删除资源规格 ' + p.name);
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
        title="资源规格"
        subtitle="建会话时可选的一档 CPU / 内存预设：选中后覆盖模板默认规格，仍受单实例上限与配额约束；默认规格全局唯一。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button className="btn btn--primary" type="button" onClick={() => setEditing(null)}>
              <PlusOutlined /> 新建规格
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && profiles.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有资源规格"
            hint="新建规格后可在「新建会话」里选用；不选则按模板默认规格。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => setEditing(null)}>
                新建规格
              </button>
            }
          />
        </div>
      ) : null}

      {profiles.length ? (
        <div className="panel">
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>CPU</th>
                  <th>内存</th>
                  <th>默认</th>
                  <th>状态</th>
                  <th>排序</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {profiles.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <div className="name">
                        <b>{p.name}</b>
                        {p.description ? <small>{p.description}</small> : null}
                      </div>
                    </td>
                    <td className="mono">{p.cpu} 核</td>
                    <td className="mono">
                      {p.memory_mb} MB
                      {p.memory_mb >= 1024 ? `（${Math.round((p.memory_mb / 1024) * 10) / 10} GB）` : ''}
                    </td>
                    <td>{p.is_default ? <Chip tone="ok">默认</Chip> : '—'}</td>
                    <td>
                      <Chip tone={p.enabled ? 'ok' : ''}>{p.enabled ? '启用' : '停用'}</Chip>
                    </td>
                    <td className="mono">{p.sort_order}</td>
                    <td className="act">
                      {!p.is_default && p.enabled ? (
                        <button className="btn btn--sm" type="button" onClick={() => setDefault(p)}>
                          设为默认
                        </button>
                      ) : null}
                      <button className="btn btn--sm" type="button" onClick={() => setEditing(p)}>
                        编辑
                      </button>
                      <button className="btn btn--sm btn--danger" type="button" onClick={() => remove(p)}>
                        删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {editing !== undefined ? (
        <ProfileModal
          profile={editing}
          onClose={() => setEditing(undefined)}
          onDone={() => {
            setEditing(undefined);
            state.reload();
          }}
        />
      ) : null}
    </>
  );
}

function ProfileModal({
  profile,
  onClose,
  onDone,
}: {
  profile: ResourceProfile | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<ProfileForm>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    form.setFieldsValue({
      name: profile?.name || '',
      description: profile?.description || '',
      cpu: profile?.cpu ?? 4,
      memory_mb: profile?.memory_mb ?? 8192,
      sort_order: profile?.sort_order ?? 0,
      enabled: profile?.enabled ?? true,
      is_default: profile?.is_default ?? false,
    });
  }, [profile, form]);

  async function submit() {
    try {
      const v = await form.validateFields();
      const body = {
        name: v.name.trim(),
        description: v.description?.trim() || null,
        cpu: v.cpu,
        memory_mb: v.memory_mb,
        sort_order: v.sort_order,
        enabled: !!v.enabled,
        is_default: !!v.is_default,
      };
      setBusy(true);
      if (profile) await api.patch(`/resource-profiles/${encodeURIComponent(profile.id)}`, body);
      else await api.post('/resource-profiles', body);
      message.success(profile ? '已保存资源规格' : '已创建资源规格 ' + v.name);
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
      title={profile ? '编辑资源规格' : '新建资源规格'}
      onCancel={onClose}
      footer={null}
      destroyOnClose
      width={560}
    >
      <Form form={form} layout="vertical" onFinish={submit}>
        <Form.Item label="规格名称" name="name" rules={[{ required: true, message: '请填写规格名称' }]}>
          <Input placeholder="例如 标准开发 4C/8G" maxLength={120} />
        </Form.Item>
        <Form.Item label="描述（可选）" name="description">
          <Input maxLength={200} />
        </Form.Item>
        <div className="form-grid form-grid--3">
          <Form.Item label="CPU 核" name="cpu" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1} max={16} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="内存 MB" name="memory_mb" rules={[{ required: true, message: '必填' }]}>
            <InputNumber min={1024} max={32768} step={512} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="排序" name="sort_order">
            <InputNumber min={0} max={10000} style={{ width: '100%' }} />
          </Form.Item>
        </div>
        <div style={{ display: 'flex', gap: 20, marginBottom: 14 }}>
          <Form.Item name="enabled" valuePropName="checked" noStyle>
            <Checkbox>启用</Checkbox>
          </Form.Item>
          <Form.Item name="is_default" valuePropName="checked" noStyle>
            <Checkbox>设为默认规格</Checkbox>
          </Form.Item>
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
