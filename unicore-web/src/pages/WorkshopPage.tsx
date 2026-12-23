import { useEffect, useState } from 'react';
import { App, Checkbox, Form, Input, InputNumber, Modal, Select } from 'antd';
import { api, request } from '../api/client';
import { useAsync } from '../hooks/useAsync';
import { Empty, PageHead } from '../components/ui';
import { Link, useLocation, useNavigate } from 'react-router-dom';

interface Base { code: string; name: string; version: string; cpu: number; memory_mb: number; access_mode: string; is_workshop: boolean }
interface Task {
  id: string; name: string; closed_at: string | null;
  base_image_name: string; base_version: string; base_repository: string | null; base_is_workshop: boolean; base_legacy_repository: boolean;
  session: { session_no: string; status: string; instances: Array<{ instance_no: string; status: string }> };
  saves: Array<{ id: string; status: string; image_name: string; version: string; error: string | null;
    validation_confirmed_at: string | null; template_release_id: string | null;
    validation_session: { status: string; instances: Array<{ status: string }> } | null }>;
}

const saveStatus: Record<string, string> = {
  queued: '等待保存', stopping: '正在停止', saving: '正在保存', pushing: '正在推送',
  succeeded: '镜像已保存', failed: '保存失败',
};

function suggestRepository(name: string) {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63).replace(/-+$/, '');
}

export default function WorkshopPage() {
  const { message, modal } = App.useApp();
  const location = useLocation();
  const navigate = useNavigate();
  const bases = useAsync<{ items: Base[] }>(() => api.get('/workshop/bases'), []);
  const tasks = useAsync<{ items: Task[] }>(() => api.get('/workshop/tasks'), [], { pollMs: 4000 });
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState('');
  const [saveTask, setSaveTask] = useState<Task | null>(null);
  const [saveKey, setSaveKey] = useState('');
  const [repoEdited, setRepoEdited] = useState(false);
  const [form] = Form.useForm<{ name: string; base_code: string; ttl_minutes: number }>();
  const [saveForm] = Form.useForm<{ image_name: string; repository_name?: string; version: string; description?: string; confirmed: boolean }>();

  useEffect(() => {
    const code = new URLSearchParams(location.search).get('base');
    if (!code || !bases.data) return;
    if (bases.data.items.some(b => b.code === code)) {
      setKey(crypto.randomUUID());
      form.resetFields();
      form.setFieldsValue({ base_code: code });
      setOpen(true);
    } else {
      message.warning('该环境当前不能用于定制，请重新选择基础环境');
    }
    navigate('/workshop', { replace: true });
  }, [location.search, bases.data, form, message, navigate]);

  async function create() {
    const values = await form.validateFields();
    setBusy(true);
    try {
      await request('/workshop/tasks', {
        method: 'POST', headers: { 'Idempotency-Key': key }, body: values,
      });
      setOpen(false);
      message.success('定制环境已提交，等待启动');
      tasks.reload();
    } catch (e) {
      message.error((e as Error).message);
    } finally { setBusy(false); }
  }

  async function save() {
    const values = await saveForm.validateFields();
    if (!saveTask) return;
    setBusy(true);
    try {
      await request(`/workshop/tasks/${encodeURIComponent(saveTask.id)}/saves`, {
        method: 'POST', headers: { 'Idempotency-Key': saveKey }, body: values,
      });
      setSaveTask(null);
      message.success('保存任务已提交，请等待');
      tasks.reload();
    } catch (e) { message.error((e as Error).message); }
    finally { setBusy(false); }
  }

  async function access(task: Task) {
    try {
      const result = await api.post<{ url: string }>(`/workshop/tasks/${encodeURIComponent(task.id)}/access`);
      window.open(result.url, '_blank', 'noopener,noreferrer');
    } catch (e) { message.error((e as Error).message); }
  }

  async function saveAction(task: Task, action: 'validate' | 'validation-access' | 'confirm' | 'publish') {
    const save = task.saves[0];
    const path = `/workshop/tasks/${encodeURIComponent(task.id)}/saves/${encodeURIComponent(save.id)}/${action}`;
    try {
      if (action === 'validation-access') {
        const result = await api.post<{ url: string }>(path);
        window.open(result.url, '_blank', 'noopener,noreferrer');
        return;
      }
      await api.post(path, action === 'confirm' ? { confirmed: true } : undefined);
      message.success(action === 'validate' ? '验证实例已提交，请等待运行' : action === 'confirm' ? '已确认验证' : '模板已发布');
      tasks.reload();
    } catch (e) { message.error((e as Error).message); }
  }

  function close(task: Task) {
    modal.confirm({
      title: '结束定制任务',
      content: '定制容器将被删除，工作区默认保留。请确认不再需要其中尚未保存的改动。',
      okText: '结束任务', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/workshop/tasks/${encodeURIComponent(task.id)}`);
          message.success('任务已结束');
          tasks.reload();
        } catch (e) { message.error((e as Error).message); }
      },
    });
  }

  return <>
    <PageHead title="实训环境工坊" subtitle="选择已验证的桌面、网页环境或已发布的工坊环境，定制并保存新版本。"
      actions={<button className="btn btn--primary" type="button" onClick={() => {
        setKey(crypto.randomUUID()); form.resetFields(); setOpen(true);
      }}>新建定制环境</button>} />
    {(bases.error || tasks.error) && <div className="uc-alert">{bases.error || tasks.error}</div>}
    <div className="panel"><div className="panel__bd">
      {!tasks.data?.items.length ? <Empty title="还没有定制任务" hint="选择一个已验证的基础环境开始。" /> :
        <div className="table-wrap"><table className="table list-table"><thead><tr><th>环境名称</th><th>会话</th><th>实例状态</th><th>最近保存</th><th>操作</th></tr></thead>
          <tbody>{tasks.data.items.map(task => <tr key={task.id}>
            <td>{task.name}</td><td>{task.session.instances[0] ?
              <Link to={`/instances/${task.session.session_no}/${task.session.instances[0].instance_no}`}>{task.session.session_no}</Link>
              : task.session.session_no}</td>
            <td>{task.closed_at ? '已结束' : task.session.instances[0]?.status || task.session.status}</td>
            <td>{task.saves?.length ? <>{saveStatus[task.saves[0].status] || task.saves[0].status} · {task.saves[0].image_name} v{task.saves[0].version}
              {task.saves[0].validation_session && <div>验证实例 · {task.saves[0].validation_session.instances[0]?.status || task.saves[0].validation_session.status}</div>}
              {task.saves[0].template_release_id && <div>模板已发布，请在模板管理中授权业务平台</div>}
              {task.saves[0].error && <div className="uc-alert">{task.saves[0].error}。定制容器保留，检查后可使用新版本重试。</div>}</> : '—'}</td>
            <td>{!task.closed_at && <>
              <button className="btn btn--sm" type="button" disabled={task.session.instances[0]?.status !== 'running'} onClick={() => access(task)}>进入环境</button>{' '}
              <button className="btn btn--sm" type="button"
                disabled={!['running', 'stopped'].includes(task.session.instances[0]?.status || '') ||
                  ['queued', 'stopping', 'saving', 'pushing'].includes(task.saves?.[0]?.status || '')}
                onClick={() => { setSaveKey(crypto.randomUUID()); setRepoEdited(false); saveForm.resetFields();
                  saveForm.setFieldsValue({ image_name: task.base_is_workshop ? task.base_image_name : task.name,
                    repository_name: suggestRepository(task.base_is_workshop ? task.base_image_name : task.name),
                    version: task.base_is_workshop ? '' : '1.0.0', confirmed: false }); setSaveTask(task); }}>保存环境</button>{' '}
              <button className="btn btn--sm" type="button" onClick={() => close(task)}>结束</button>{' '}
            </>}
              {task.saves?.[0]?.status === 'succeeded' && <>
                <button className="btn btn--sm" type="button" onClick={() => saveAction(task, 'validate')}>创建验证实例</button>{' '}
                {task.saves[0].validation_session?.instances[0]?.status === 'running' && <>
                  <button className="btn btn--sm" type="button" onClick={() => saveAction(task, 'validation-access')}>进入验证环境</button>{' '}
                  {!task.saves[0].validation_confirmed_at && <button className="btn btn--sm" type="button" onClick={() =>
                    modal.confirm({ title: '确认验证结果', content: '请确认环境入口、所安装的软件和工作区读写均已正常，再确认验证。',
                      onOk: () => saveAction(task, 'confirm') })}>确认验证</button>}{' '}
                </>}
                {task.saves[0].validation_confirmed_at && !task.saves[0].template_release_id &&
                  <button className="btn btn--sm" type="button" onClick={() => modal.confirm({
                    title: '发布实训模板', content: task.base_is_workshop
                      ? '确认后发布已有模板的新版本。已授权平台的新会话会使用新版本，已有实例仍使用原版本。'
                      : '确认后生成并发布模板。业务平台需要获得授权后才能使用。',
                    onOk: () => saveAction(task, 'publish'),
                  })}>发布模板</button>}{' '}
              </>}
            </td>
          </tr>)}</tbody></table></div>}
    </div></div>
    <Modal title="新建定制环境" open={open} onCancel={() => setOpen(false)} onOk={create}
      okText="创建" cancelText="取消" confirmLoading={busy} maskClosable={!busy}>
      <p>当前定制环境默认无公网访问，系统软件安装权限有限。可从实例文件页面上传不超过 4 GiB 的离线安装包，按软件说明安装到用户目录。工作区不会包含在保存的镜像中。</p>
      <Form form={form} layout="vertical" initialValues={{ ttl_minutes: 120 }}>
        <Form.Item label="环境名称" name="name" rules={[{ required: true, whitespace: true, max: 120 }]}>
          <Input placeholder="例如 Java 开发实训环境" />
        </Form.Item>
        <Form.Item label="基础环境" name="base_code" rules={[{ required: true, message: '请选择基础环境' }]}>
          <Select placeholder="选择已验证环境" showSearch optionFilterProp="searchText" options={(bases.data?.items || []).map(b => ({
            value: b.code, label: `${b.name} · v${b.version} · ${b.access_mode === 'http' ? '网页' : '桌面'}`,
            searchText: `${b.name} ${b.code}`,
          }))} />
        </Form.Item>
        <Form.Item label="使用时长（分钟）" name="ttl_minutes" rules={[{ required: true }]}>
          <InputNumber min={5} max={480} precision={0} />
        </Form.Item>
      </Form>
    </Modal>
    <Modal title={saveTask?.base_is_workshop ? '保存新版本' : '保存为新环境'} open={!!saveTask} onCancel={() => setSaveTask(null)} onOk={save}
      okText="开始保存" cancelText="取消" confirmLoading={busy} maskClosable={!busy}>
      <p>保存时会停止定制环境。工作区挂载内容不包含在镜像中，个人文件、登录信息和缓存可能被保存，请先清理。</p>
      <Form form={saveForm} layout="vertical" onValuesChange={(changed: { image_name?: string }) => {
        if (changed.image_name !== undefined && !repoEdited) {
          saveForm.setFieldsValue({ repository_name: suggestRepository(changed.image_name) });
        }
      }}>
        <Form.Item label="环境名称" name="image_name" rules={[{ required: true, whitespace: true, max: 120 }]}>
          <Input disabled={!!saveTask?.base_is_workshop} />
        </Form.Item>
        {saveTask?.base_is_workshop && !saveTask.base_legacy_repository ? <p>新版本将保存到原有仓库 {saveTask.base_repository}。</p> :
          <Form.Item label="Harbor 仓库名称" name="repository_name"
            extra={saveTask?.base_legacy_repository
              ? '旧版本保留在原仓库，新版本保存到这里填写的新仓库。'
              : '使用小写英文、数字和分隔符，例如 java-ide。名称会出现在 Harbor 中。'}
            rules={[{ required: true, message: '请填写仓库名称' },
              { pattern: /^[a-z0-9]+(?:[._-][a-z0-9]+)*$/, message: '请使用小写英文、数字及分隔符' },
              { max: 63 }]}>
            <Input placeholder="例如 java-ide" onChange={() => setRepoEdited(true)} />
          </Form.Item>}
        <Form.Item label="版本号" name="version" rules={[{ required: true, max: 40 }]}>
          <Input placeholder={saveTask?.base_is_workshop ? `当前 v${saveTask.base_version}，请输入新版本号` : '例如 1.0.0'} />
        </Form.Item>
        <Form.Item label="变更说明" name="description"><Input.TextArea maxLength={2000} /></Form.Item>
        <Form.Item name="confirmed" valuePropName="checked"
          rules={[{ validator: (_, value) => value ? Promise.resolve() : Promise.reject(new Error('请先确认')) }]}>
          <Checkbox>已关闭安装程序并检查个人数据，了解工作区不包含在镜像中</Checkbox>
        </Form.Item>
      </Form>
    </Modal>
  </>;
}
