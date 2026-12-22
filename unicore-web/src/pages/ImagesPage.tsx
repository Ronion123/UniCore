import { useEffect, useState } from 'react';
import { App as AntdApp, Form, Input, InputNumber, Modal } from 'antd';
import { PlusOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { ImageOut, ImageVersion, ImagePullTask } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { fmtSize, shortDigest, shortRef } from '../utils/format';

export default function ImagesPage() {
  const { message, modal } = AntdApp.useApp();
  const state = useAsync<{ items: ImageOut[] }>(() => api.get('/images'), []);
  const [imageModal, setImageModal] = useState<{ image: ImageOut | null } | null>(null);
  const [versionModal, setVersionModal] = useState<{ image: ImageOut; version: ImageVersion | null } | null>(null);
  const [warming, setWarming] = useState<Record<string, boolean>>({});

  const images = state.data?.items || [];

  function deleteImage(img: ImageOut) {
    modal.confirm({
      title: '删除镜像',
      content: `删除镜像 ${img.name} 及其所有草稿/已停用版本？只有不存在已发布版本的镜像可删除。`,
      okText: '删除镜像',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/images/${encodeURIComponent(img.id)}`);
          message.success('已删除镜像 ' + img.name);
          state.reload();
        } catch (e) {
          message.error((e as Error).message || '删除失败');
        }
      },
    });
  }

  function publishVersion(v: ImageVersion) {
    api
      .post(`/versions/${encodeURIComponent(v.id)}/publish`)
      .then(() => {
        message.success(`已发布 v${v.version}`);
        state.reload();
      })
      .catch((e: Error) => message.error(e.message || '发布失败'));
  }

  function disableVersion(v: ImageVersion) {
    api
      .post(`/versions/${encodeURIComponent(v.id)}/disable`)
      .then(() => {
        message.success(`已停用 v${v.version}`);
        state.reload();
      })
      .catch((e: Error) => message.error(e.message || '停用失败'));
  }

  async function prewarm(v: ImageVersion) {
    if (warming[v.id]) return;
    const key = 'prewarm-' + v.id;
    setWarming((prev) => ({ ...prev, [v.id]: true }));
    message.open({ key, type: 'loading', content: `正在预热 v${v.version} 到节点…`, duration: 0 });
    const stop = (type: 'success' | 'error', content: string) => {
      message.open({ key, type, content, duration: 2.5 });
      setWarming((prev) => ({ ...prev, [v.id]: false }));
    };
    try {
      const task = await api.post<{ task_id: string }>(`/versions/${encodeURIComponent(v.id)}/prewarm`);
      const taskId = task.task_id;
      const started = Date.now();
      const poll = async (): Promise<void> => {
        if (Date.now() - started > 5 * 60 * 1000) {
          stop('error', '预热超时，请稍后查看任务状态');
          return;
        }
        const r = await api.get<ImagePullTask>(`/image-pull-tasks/${encodeURIComponent(taskId)}`);
        if (r.status === 'failed') {
          stop('error', r.message || '预热失败');
          return;
        }
        if (r.status === 'succeeded') {
          stop('success', r.message === 'cached' ? '节点已缓存该镜像' : '镜像拉取成功');
          return;
        }
        window.setTimeout(() => {
          void poll().catch((err: Error) => stop('error', err.message || '预热失败'));
        }, 2500);
      };
      await poll();
    } catch (e) {
      stop('error', (e as Error).message || '预热失败');
    }
  }

  return (
    <>
      <PageHead
        title="镜像"
        subtitle="镜像与版本：版本中的 image_ref 与 digest 是实际运行内容；发布后固定，供模板版本选用。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button className="btn btn--primary" type="button" onClick={() => setImageModal({ image: null })}>
              <PlusOutlined /> 登记镜像
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && images.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有镜像"
            hint="先登记镜像，再新增并发布版本，模板版本就能选用了；也可以在「镜像仓库」里浏览制品直接导入。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => setImageModal({ image: null })}>
                登记镜像
              </button>
            }
          />
        </div>
      ) : null}

      {images.map((img) => {
        const hasPublished = (img.versions || []).some((v) => v.status === 'published');
        const descBits = [img.description, img.base_os ? `基础系统 ${img.base_os}` : '', img.desktop ? `桌面 ${img.desktop}` : ''].filter(Boolean);
        return (
          <div className="panel" key={img.id}>
            <div className="tpl-hd">
              <h2>{img.name}</h2>
              <Chip tone={img.status === 'published' ? 'ok' : ''}>
                {img.status === 'published' ? '已发布' : img.status === 'draft' ? '草稿' : '已停用'}
              </Chip>
              <span className="actions">
                <button className="btn btn--sm" type="button" onClick={() => setImageModal({ image: img })}>
                  编辑
                </button>
                <button className="btn btn--sm" type="button" onClick={() => setVersionModal({ image: img, version: null })}>
                  新增版本
                </button>
                {!hasPublished ? (
                  <button className="btn btn--sm btn--danger" type="button" onClick={() => deleteImage(img)}>
                    删除
                  </button>
                ) : null}
              </span>
            </div>
            {descBits.length ? <p className="tpl-desc">{descBits.join(' · ')}</p> : null}

            {img.versions.length === 0 ? (
              <div className="panel__bd" style={{ paddingTop: 0 }}>
                <Empty title="还没有镜像版本" hint="点「新增版本」填写 image_ref 与 digest。" />
              </div>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>版本</th>
                      <th>状态</th>
                      <th>镜像引用</th>
                      <th>摘要</th>
                      <th>大小</th>
                      <th>来源</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {img.versions.map((v) => {
                      const isDraft = v.status === 'draft';
                      const isPublished = v.status === 'published';
                      const canWarm = isPublished && (v.image_ref || '').includes('@sha256:');
                      return (
                        <tr key={v.id}>
                          <td className="mono">v{v.version}</td>
                          <td>
                            <Chip tone={isPublished ? 'ok' : isDraft ? '' : 'warn'}>
                              {isPublished ? '已发布' : isDraft ? '草稿' : '已停用'}
                            </Chip>
                          </td>
                          <td>
                            <span className="mono" title={v.image_ref}>
                              {shortRef(v.image_ref, 64)}
                            </span>
                          </td>
                          <td>
                            <span className="mono" title={v.digest || ''}>
                              {shortDigest(v.digest)}
                            </span>
                          </td>
                          <td className="mono">{fmtSize(v.size_bytes)}</td>
                          <td>
                            <Chip>{v.source === 'registry' ? '仓库导入' : '手工登记'}</Chip>
                          </td>
                          <td className="act">
                            {isDraft && v.source !== 'registry' ? (
                              <button
                                className="btn btn--sm"
                                type="button"
                                onClick={() => setVersionModal({ image: img, version: v })}
                              >
                                编辑
                              </button>
                            ) : null}
                            {isDraft ? (
                              <button className="btn btn--sm" type="button" onClick={() => publishVersion(v)}>
                                发布
                              </button>
                            ) : null}
                            {canWarm ? (
                              <button
                                className="btn btn--sm"
                                type="button"
                                disabled={!!warming[v.id]}
                                onClick={() => prewarm(v)}
                              >
                                <ThunderboltOutlined /> {warming[v.id] ? '预热中…' : '预热'}
                              </button>
                            ) : null}
                            {isPublished ? (
                              <button className="btn btn--sm" type="button" onClick={() => disableVersion(v)}>
                                停用
                              </button>
                            ) : null}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        );
      })}

      {imageModal ? (
        <ImageModal
          image={imageModal.image}
          onClose={() => setImageModal(null)}
          onDone={() => {
            setImageModal(null);
            state.reload();
          }}
        />
      ) : null}

      {versionModal ? (
        <ImageVersionModal
          image={versionModal.image}
          version={versionModal.version}
          onClose={() => setVersionModal(null)}
          onDone={() => {
            setVersionModal(null);
            state.reload();
          }}
        />
      ) : null}
    </>
  );
}

function ImageModal({
  image,
  onClose,
  onDone,
}: {
  image: ImageOut | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<{ name: string; description?: string; base_os?: string; desktop?: string }>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    form.setFieldsValue({
      name: image?.name || '',
      description: image?.description || '',
      base_os: image?.base_os || '',
      desktop: image?.desktop || '',
    });
  }, [image, form]);

  async function submit() {
    try {
      const v = await form.validateFields();
      const body = {
        name: v.name.trim(),
        description: v.description?.trim() || null,
        runtime_type: 'docker',
        base_os: v.base_os?.trim() || null,
        desktop: v.desktop?.trim() || null,
      };
      setBusy(true);
      if (image) await api.patch(`/images/${encodeURIComponent(image.id)}`, body);
      else await api.post('/images', body);
      message.success(image ? '已保存镜像' : '已登记镜像 ' + v.name);
      onDone();
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error((e as Error).message || '保存失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open title={image ? '编辑镜像' : '登记镜像'} onCancel={onClose} footer={null} destroyOnClose width={560}>
      <Form form={form} layout="vertical" onFinish={submit}>
        <Form.Item label="镜像名称" name="name" rules={[{ required: true, message: '请填写镜像名称' }]}>
          <Input placeholder="例如 code-server Web IDE" maxLength={120} />
        </Form.Item>
        <Form.Item label="描述（可选）" name="description">
          <Input.TextArea rows={2} />
        </Form.Item>
        <div className="form-grid">
          <Form.Item label="基础系统（可选）" name="base_os">
            <Input placeholder="例如 debian-12 / ubuntu-22.04" maxLength={64} />
          </Form.Item>
          <Form.Item label="桌面类型（可选）" name="desktop">
            <Input placeholder="例如 kasmvnc / 无" maxLength={64} />
          </Form.Item>
        </div>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? '保存中…' : image ? '保存' : '登记镜像'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}

function ImageVersionModal({
  image,
  version,
  onClose,
  onDone,
}: {
  image: ImageOut;
  version: ImageVersion | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<{
    version: string;
    image_ref: string;
    digest?: string;
    size_gb?: number;
    os_release?: string;
    desktop_user?: string;
    notes?: string;
  }>();
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    form.setFieldsValue({
      version: version?.version || '',
      image_ref: version?.image_ref || '',
      digest: version?.digest || '',
      size_gb: version?.size_bytes ? Math.round((version.size_bytes / 1e9) * 1000) / 1000 : undefined,
      os_release: version?.os_release || '',
      desktop_user: version?.desktop_user || '',
      notes: version?.notes || '',
    });
  }, [version, form]);

  async function submit() {
    try {
      const v = await form.validateFields();
      const sizeBytes = !v.size_gb || v.size_gb < 0 ? 0 : Math.round(v.size_gb * 1e9);
      const payload = {
        image_ref: v.image_ref.trim(),
        digest: v.digest?.trim() || null,
        size_bytes: sizeBytes,
        os_release: v.os_release?.trim() || null,
        desktop_user: v.desktop_user?.trim() || null,
        notes: v.notes?.trim() || null,
      };
      setBusy(true);
      if (version) {
        await api.patch(`/versions/${encodeURIComponent(version.id)}`, payload);
        message.success(`已保存镜像版本 v${version.version}`);
      } else {
        await api.post(`/images/${encodeURIComponent(image.id)}/versions`, { ...payload, version: v.version.trim() });
        message.success(`已创建镜像版本 v${v.version}（草稿），记得点「发布」`);
      }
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
      title={version ? `编辑镜像版本 v${version.version}` : '新增镜像版本'}
      onCancel={onClose}
      footer={null}
      destroyOnClose
      width={600}
    >
      <p className="hint" style={{ marginTop: 0 }}>
        镜像 <b>{image.name}</b>
        {version ? ' · 草稿版本可改 image_ref / digest / 大小 / 元数据；发布后固定不可改。' : '：创建草稿版本，确认后点「发布」；发布后版本不可修改。'}
      </p>
      <Form form={form} layout="vertical" onFinish={submit}>
        <div className="form-grid">
          <Form.Item label="版本号" name="version" rules={[{ required: true, message: '请填写版本号' }]}>
            <Input placeholder="1.0.0" maxLength={40} disabled={!!version} />
          </Form.Item>
          <Form.Item label="大小（GB，可空）" name="size_gb">
            <InputNumber min={0} step={0.1} style={{ width: '100%' }} />
          </Form.Item>
        </div>
        <Form.Item label="镜像引用 image_ref" name="image_ref" rules={[{ required: true, message: '请填写 image_ref' }]}>
          <Input placeholder="例如 192.168.22.244/base-images/code-server@sha256:…" />
        </Form.Item>
        <Form.Item label="摘要 digest（可空）" name="digest">
          <Input placeholder="sha256:…" />
        </Form.Item>
        <div className="form-grid">
          <Form.Item label="OS 版本（可空）" name="os_release">
            <Input placeholder="例如 Ubuntu 22.04" maxLength={120} />
          </Form.Item>
          <Form.Item label="桌面用户（可空）" name="desktop_user">
            <Input placeholder="例如 kasm-user / coder" maxLength={40} />
          </Form.Item>
        </div>
        <Form.Item label="备注（可空）" name="notes">
          <Input maxLength={300} />
        </Form.Item>
        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy}>
            {busy ? '保存中…' : version ? '保存' : '创建版本'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}
