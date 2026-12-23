import { useEffect, useMemo, useState } from 'react';
import { App as AntdApp, Form, Input, InputNumber, Modal, Select } from 'antd';
import { useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { useUiStore } from '../store/ui';
import type { ResourceProfile, TemplateOut } from '../api/types';

interface NewSessionForm {
  template_code: string;
  name?: string;
  external_user_id: string;
  ttl_minutes: number;
  resource_profile_id?: string;
}

export default function NewSessionModal() {
  const { message } = AntdApp.useApp();
  const navigate = useNavigate();
  const open = useUiStore((s) => s.newSessionOpen);
  const close = useUiStore((s) => s.closeNewSession);
  const [form] = Form.useForm<NewSessionForm>();
  const [templates, setTemplates] = useState<TemplateOut[]>([]);
  const [profiles, setProfiles] = useState<ResourceProfile[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!open) return;
    setError('');
    setLoading(true);
    Promise.all([api.get<{ items: TemplateOut[] }>('/templates'), api.get<{ items: ResourceProfile[] }>('/resource-profiles')])
      .then(([tpl, prof]) => {
        setTemplates(tpl.items || []);
        setProfiles((prof.items || []).filter((p) => p.enabled));
        form.setFieldsValue({
          external_user_id: `student_${100 + Math.floor(Math.random() * 900)}`,
          ttl_minutes: 30,
          template_code: undefined,
          resource_profile_id: undefined,
          name: '',
        });
      })
      .catch((err: Error) => setError(err.message || '读取模板/规格失败'))
      .finally(() => setLoading(false));
  }, [open, form]);

  const published = useMemo(
    () => templates.filter((t) => t.status === 'published' && t.latest_release),
    [templates],
  );

  async function onFinish(values: NewSessionForm) {
    setSubmitting(true);
    setError('');
    try {
      const body: Record<string, unknown> = {
        template_code: values.template_code,
        name: (values.name || '').trim(),
        external_user_id: values.external_user_id.trim(),
        ttl_minutes: values.ttl_minutes || 30,
      };
      if (values.resource_profile_id) body.resource_profile_id = values.resource_profile_id;
      const created = await api.post<{ session_no: string }>('/sessions', body);
      message.success(`已创建 ${created.session_no}，正在调度…`);
      close();
      form.resetFields();
      navigate('/instances');
    } catch (err) {
      setError((err as Error).message || '创建失败');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal
      open={open}
      title="新建会话"
      width={560}
      onCancel={close}
      destroyOnClose
      footer={null}
      maskClosable={!submitting}
    >
      {error ? <div className="uc-alert">{error}</div> : null}
      <Form<NewSessionForm>
        form={form}
        layout="vertical"
        onFinish={onFinish}
        disabled={submitting || loading}
        initialValues={{ ttl_minutes: 30 }}
      >
        <Form.Item
          label="模板"
          name="template_code"
          rules={[{ required: true, message: '请选择已发布模板' }]}
        >
          <Select
            showSearch
            optionFilterProp="searchText"
            placeholder={published.length ? '选择已发布模板' : '暂无已发布模板，请先到「模板」发布版本'}
            options={published.map((t) => ({
              value: t.code,
              label: `${t.name}（v${t.latest_release?.version}）`,
              searchText: `${t.name} ${t.code}`,
            }))}
          />
        </Form.Item>

        <Form.Item label="会话名称（可选）" name="name">
          <Input placeholder="例如：机械臂实训" maxLength={200} />
        </Form.Item>

        <div className="form-grid">
          <Form.Item
            label="外部用户 ID"
            name="external_user_id"
            rules={[{ required: true, message: '请填写外部用户 ID' }, { max: 100, message: '最多 100 字符' }]}
          >
            <Input placeholder="student_001" maxLength={100} />
          </Form.Item>
          <Form.Item
            label="TTL（分钟）"
            name="ttl_minutes"
            rules={[{ required: true, message: '请填写 TTL' }]}
          >
            <InputNumber min={5} max={480} style={{ width: '100%' }} />
          </Form.Item>
        </div>

        <Form.Item label="资源规格（可选，覆盖模板默认规格）" name="resource_profile_id">
          <Select
            allowClear
            placeholder="按模板默认"
            options={profiles.map((p) => ({
              value: p.id,
              label: `${p.name}（${p.cpu}C / ${Math.round(p.memory_mb / 1024)}G${p.is_default ? ' · 默认' : ''}）`,
            }))}
          />
        </Form.Item>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 4 }}>
          <button className="btn" type="button" onClick={close} disabled={submitting}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={submitting || loading}>
            {submitting ? '创建中…' : '创建会话'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}
