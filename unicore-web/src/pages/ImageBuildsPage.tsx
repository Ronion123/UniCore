import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { App as AntdApp, Checkbox, Form, Input, Modal, Select } from 'antd';
import { BuildOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { ImageBuild, ImageOut, RegistryItem } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { fmtSize, fmtTime, fmtTimeShort, shortRef } from '../utils/format';
import type { Tone } from '../utils/format';

const ACTIVE = ['queued', 'building', 'pushing'];

const BUILD_STATUS: Record<string, [string, Tone]> = {
  queued: ['排队中', 'warn'],
  building: ['构建中', 'info'],
  pushing: ['推送中', 'info'],
  succeeded: ['成功', 'ok'],
  failed: ['失败', 'bad'],
  canceled: ['已取消', ''],
};

function buildStatusChip(status: string) {
  const [label, tone] = BUILD_STATUS[status] || [status, ''];
  return <Chip tone={tone}>{label}</Chip>;
}

function durationText(b: ImageBuild): string {
  if (!b.started_at) return '—';
  if (!b.finished_at) return '进行中…';
  const sec = Math.max(0, Math.round((new Date(b.finished_at).getTime() - new Date(b.started_at).getTime()) / 1000));
  if (sec < 60) return `${sec} 秒`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return s ? `${m} 分 ${s} 秒` : `${m} 分钟`;
}

/** 镜像构建：Dockerfile → 推 Harbor → 自动生成镜像版本草稿。 */
export default function ImageBuildsPage() {
  const { message, modal } = AntdApp.useApp();
  const location = useLocation();
  const state = useAsync<{ items: ImageBuild[] }>(() => api.get('/image-builds'), [], { pollMs: 2500 });
  const meta = useAsync<{ images: ImageOut[]; registries: RegistryItem[] }>(async () => {
    const [i, r] = await Promise.all([
      api.get<{ items: ImageOut[] }>('/images'),
      api.get<{ items: RegistryItem[] }>('/registries'),
    ]);
    return { images: i.items || [], registries: r.items || [] };
  }, []);
  const builds = state.data?.items || [];
  const [keyword, setKeyword] = useState('');
  const [newOpen, setNewOpen] = useState(false);
  const [cloneFrom, setCloneFrom] = useState<ImageBuild | null>(null);
  const [detailId, setDetailId] = useState<string | null>(null);
  const autoOpened = useRef(false);

  useEffect(() => {
    if (autoOpened.current) return;
    if (new URLSearchParams(location.search).get('new') === '1') {
      autoOpened.current = true;
      setNewOpen(true);
    }
  }, [location.search]);

  const filtered = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    if (!kw) return builds;
    return builds.filter((b) =>
      `${b.name} ${b.repository} ${b.tag} ${b.image_name} ${b.base_image_ref}`.toLowerCase().includes(kw),
    );
  }, [builds, keyword]);

  const detail = detailId ? builds.find((b) => b.id === detailId) || null : null;

  function cancelBuild(b: ImageBuild) {
    modal.confirm({
      title: '取消构建',
      content: `取消「${b.name}」？取消后不会再生成镜像版本；构建节点上已开始的步骤可能需要一点时间才停止。`,
      okText: '取消构建',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.post(`/image-builds/${encodeURIComponent(b.id)}/cancel`);
          message.success('已取消构建');
          state.reload();
        } catch (e) {
          message.error((e as Error).message || '取消失败');
        }
      },
    });
  }

  return (
    <>
      <PageHead
        title="镜像构建"
        subtitle="用 Dockerfile 在平台内构建镜像并推送到 Harbor；成功后自动生成镜像版本草稿（发布仍需人工确认）。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button
              className="btn btn--primary"
              type="button"
              onClick={() => {
                setCloneFrom(null);
                setNewOpen(true);
              }}
            >
              <PlusOutlined /> 构建镜像
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && builds.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有构建任务"
            hint="选一个 Harbor 仓库与平台已有的基础镜像，写 Dockerfile 指令；平台构建并推送后会生成镜像版本草稿，去「镜像」发布即可。"
            action={
              <button
                className="btn btn--primary"
                type="button"
                onClick={() => {
                  setCloneFrom(null);
                  setNewOpen(true);
                }}
              >
                构建镜像
              </button>
            }
          />
        </div>
      ) : null}

      {builds.length ? (
        <>
          <div className="toolbar">
            <input
              className="input"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
              placeholder="搜索构建名称 / 仓库 / 标签 / 镜像名…"
              aria-label="搜索构建任务"
              style={{ width: 300, maxWidth: '100%' }}
            />
            <span className="count">共 {filtered.length} 个构建任务</span>
          </div>

          <div className="panel">
            {filtered.length ? (
              <div className="table-wrap">
                <table className="table list-table">
                  <thead>
                    <tr>
                      <th>构建</th>
                      <th>状态</th>
                      <th className="col-opt">基础镜像</th>
                      <th>产物</th>
                      <th className="col-opt">创建时间</th>
                      <th className="th-act">操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((b) => {
                      const active = ACTIVE.includes(b.status);
                      return (
                        <tr key={b.id}>
                          <td>
                            <div className="name">
                              <b>{b.name}</b>
                              <small title={`${b.repository}:${b.tag}`}>
                                <span className="mono">
                                  {b.repository}:{b.tag}
                                </span>
                                {b.description ? ` · ${b.description}` : ''}
                              </small>
                            </div>
                          </td>
                          <td>{buildStatusChip(b.status)}</td>
                          <td className="col-opt">
                            <span className="mono cell-ref" title={b.base_image_ref}>
                              {shortRef(b.base_image_ref, 34)}
                            </span>
                          </td>
                          <td>
                            {b.status === 'succeeded' ? (
                              <div style={{ lineHeight: 1.5 }}>
                                <b style={{ fontWeight: 600, fontSize: 13 }}>{b.image_name}</b>{' '}
                                <span className="mono">v{b.version}</span>{' '}
                                <Chip tone="info">草稿</Chip>
                              </div>
                            ) : b.status === 'failed' ? (
                              <span className="muted" title={b.error || ''}>
                                {b.error ? `${b.error.slice(0, 26)}${b.error.length > 26 ? '…' : ''}` : '构建失败'}
                              </span>
                            ) : (
                              <span className="muted">—</span>
                            )}
                          </td>
                          <td className="col-opt mono" style={{ whiteSpace: 'nowrap' }}>
                            {fmtTimeShort(b.created_at)}
                            <div className="cell-sub">{durationText(b)}</div>
                          </td>
                          <td className="act">
                            <span className="act-links">
                              <button className="act-link" type="button" onClick={() => setDetailId(b.id)}>
                                详情
                              </button>
                              {active ? (
                                <button
                                  className="act-link act-link--danger"
                                  type="button"
                                  onClick={() => cancelBuild(b)}
                                >
                                  取消
                                </button>
                              ) : null}
                              {b.status === 'succeeded' ? (
                                <Link className="act-link" to="/images">
                                  去镜像
                                </Link>
                              ) : null}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <Empty title="没有匹配的构建任务" hint="换个关键词试试。" />
            )}
          </div>
        </>
      ) : null}

      {newOpen ? (
        <ImageBuildModal
          registries={meta.data?.registries || []}
          images={meta.data?.images || []}
          initial={cloneFrom}
          onClose={() => setNewOpen(false)}
          onDone={(id) => {
            setNewOpen(false);
            state.reload();
            setDetailId(id);
          }}
        />
      ) : null}

      {detail ? (
        <BuildDetailModal
          build={detail}
          onClose={() => setDetailId(null)}
          onCancel={() => cancelBuild(detail)}
          onClone={() => {
            setCloneFrom(detail);
            setDetailId(null);
            setNewOpen(true);
          }}
        />
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ */
/* 构建弹窗                                                            */
/* ------------------------------------------------------------------ */

interface BuildForm {
  name: string;
  registry_id: string;
  repo_tail: string;
  tag: string;
  image_name: string;
  version?: string;
  base_image_version_id: string;
  instructions: string;
  allow_network: boolean;
  description?: string;
}

const DEFAULT_INSTRUCTIONS = 'USER root\nRUN echo "built by UniCore" > /opt/unicore-build.txt\n';

function repoPrefix(reg: RegistryItem | undefined): string {
  const project = (reg?.project || '').replace(/\/+$/, '');
  return project ? `${project}/` : '';
}

function ImageBuildModal({
  registries,
  images,
  initial,
  onClose,
  onDone,
}: {
  registries: RegistryItem[];
  images: ImageOut[];
  initial: ImageBuild | null;
  onClose: () => void;
  onDone: (id: string) => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<BuildForm>();
  const [busy, setBusy] = useState(false);
  const harborRegs = useMemo(
    () => registries.filter((r) => r.type === 'harbor' && r.status === 'active'),
    [registries],
  );
  const selectedRegId = Form.useWatch('registry_id', form);
  const selectedReg = harborRegs.find((r) => r.id === selectedRegId);

  // meta（仓库 / 镜像列表）可能晚于弹窗到达：到齐后补选第一个 Harbor 仓库，避免表单里 registry 为空。
  useEffect(() => {
    if (!selectedRegId && harborRegs.length) {
      form.setFieldsValue({ registry_id: harborRegs[0].id });
    }
  }, [harborRegs, selectedRegId, form]);

  const baseOptions = useMemo(() => {
    const out: Array<{ value: string; label: string }> = [];
    for (const im of images) {
      for (const v of im.versions || []) {
        if (v.status === 'published' && v.source === 'registry') {
          out.push({ value: v.id, label: `${im.name} · v${v.version} · ${shortRef(v.image_ref, 46)}` });
        }
      }
    }
    return out;
  }, [images]);

  useEffect(() => {
    form.resetFields();
    if (initial) {
      const reg = harborRegs.find((r) => r.id === initial.registry_id);
      const prefix = repoPrefix(reg);
      let tail = initial.repository;
      if (prefix && tail.startsWith(prefix)) tail = tail.slice(prefix.length);
      form.setFieldsValue({
        name: initial.name,
        registry_id: initial.registry_id,
        repo_tail: tail,
        tag: initial.tag,
        image_name: initial.image_name,
        version: initial.version,
        base_image_version_id: initial.base_image_version_id,
        instructions: initial.instructions || '',
        allow_network: initial.allow_network,
        description: initial.description || '',
      });
    } else {
      form.setFieldsValue({
        registry_id: harborRegs[0]?.id,
        instructions: DEFAULT_INSTRUCTIONS,
        allow_network: false,
        version: '',
        description: '',
        repo_tail: '',
        tag: '',
        image_name: '',
        name: '',
      } as unknown as BuildForm);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial]);

  async function submit() {
    let v: BuildForm;
    try {
      v = await form.validateFields();
    } catch {
      return;
    }
    const reg = harborRegs.find((r) => r.id === v.registry_id);
    if (!reg) {
      message.error('请选择 Harbor 仓库');
      return;
    }
    const prefix = repoPrefix(reg);
    let tail = (v.repo_tail || '').trim().replace(/^\/+|\/+$/g, '');
    if (prefix && tail.startsWith(prefix)) tail = tail.slice(prefix.length);
    tail = tail.replace(/^\/+|\/+$/g, '');
    if (!tail) {
      message.error('请填写仓库路径（项目前缀已自动补全）');
      return;
    }
    setBusy(true);
    try {
      const payload = {
        name: v.name.trim(),
        registry_id: reg.id,
        repository: prefix + tail,
        tag: v.tag.trim(),
        version: v.version?.trim() || null,
        image_name: v.image_name.trim(),
        base_image_version_id: v.base_image_version_id,
        instructions: v.instructions || '',
        allow_network: !!v.allow_network,
        description: v.description?.trim() || null,
      };
      const res = await api.post<ImageBuild>('/image-builds', payload);
      message.success('已提交构建任务');
      onDone(res.id);
    } catch (e) {
      message.error((e as Error).message || '提交构建失败');
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal open title="构建镜像" onCancel={onClose} footer={null} width={760} destroyOnClose>
      <p className="hint" style={{ marginTop: 0 }}>
        在平台内用 Dockerfile 构建镜像并推送到 Harbor；成功后自动生成镜像版本<strong>草稿</strong>（去「镜像」发布后才可用于模板）。
      </p>
      <Form form={form} layout="vertical" className="build-form" onFinish={submit}>
        <div className="form-grid">
          <Form.Item label="构建名称" name="name" rules={[{ required: true, message: '请填写构建名称' }]}>
            <Input placeholder="例如：我的实训镜像 1.0.0" maxLength={120} />
          </Form.Item>
          <Form.Item
            label="目标 Harbor 仓库"
            name="registry_id"
            rules={[{ required: true, message: '请选择 Harbor 仓库' }]}
            extra={
              harborRegs.length === 0
                ? '还没有 Harbor 仓库：请先到「镜像仓库」接入一个 Harbor 类型仓库（含项目）。'
                : undefined
            }
          >
            <Select
              placeholder="选择 Harbor 仓库"
              options={harborRegs.map((r) => ({
                value: r.id,
                label: `${r.name} · ${r.endpoint}${r.project ? ` · 项目 ${r.project}` : ''}`,
              }))}
            />
          </Form.Item>
        </div>

        <div className="form-grid">
          <Form.Item
            label="仓库路径（项目前缀自动补全）"
            name="repo_tail"
            rules={[
              { required: true, message: '请填写仓库路径' },
              {
                pattern: /^[a-z0-9]+(?:[._/-][a-z0-9]+)*$/,
                message: '只允许小写字母 / 数字 / . _ - /（小写路径）',
              },
            ]}
          >
            <Input addonBefore={selectedReg ? repoPrefix(selectedReg) : '项目/'} placeholder="例如 teaching/my-image" />
          </Form.Item>
          <Form.Item
            label="标签 tag"
            name="tag"
            rules={[
              { required: true, message: '请填写标签' },
              { pattern: /^[\w][\w.-]{0,127}$/, message: '标签只允许字母 / 数字 / 下划线 / 点 / 连字符' },
            ]}
          >
            <Input placeholder="例如 1.0.0（推送前会校验标签未被占用）" />
          </Form.Item>
        </div>

        <div className="form-grid">
          <Form.Item
            label="镜像名称（镜像目录里展示）"
            name="image_name"
            rules={[{ required: true, message: '请填写镜像名称' }]}
          >
            <Input placeholder="例如：我的实训镜像" maxLength={120} />
          </Form.Item>
          <Form.Item label="版本号（留空 = 标签）" name="version">
            <Input placeholder="留空使用上面的标签" maxLength={40} />
          </Form.Item>
        </div>

        <Form.Item
          label="基础镜像（只从平台已发布的 Harbor 镜像版本里选；FROM 自动写成 @sha256）"
          name="base_image_version_id"
          rules={[{ required: true, message: '请选择基础镜像' }]}
        >
          <Select
            showSearch
            optionFilterProp="label"
            placeholder={baseOptions.length ? '选择基础镜像' : '暂无已发布的 Harbor 镜像版本，请先到「镜像」发布或从「镜像仓库」导入'}
            options={baseOptions}
          />
        </Form.Item>

        <Form.Item
          label="Dockerfile 指令（只写 FROM 之后的内容，不要写 FROM）"
          name="instructions"
          extra="FROM 行会按所选基础镜像自动生成（固定 digest）。常用指令：RUN / ENV / WORKDIR / USER（首版无构建上下文文件，COPY / ADD 暂不可用）。默认离线构建（--network none）；需要 apt / pip 时勾选下方「允许联网」。"
        >
          <Input.TextArea
            rows={5}
            maxLength={60000}
            placeholder={DEFAULT_INSTRUCTIONS}
            style={{ fontFamily: 'var(--uc-font-mono)', fontSize: 12.5, lineHeight: 1.7 }}
          />
        </Form.Item>

        <div className="form-grid">
          <Form.Item name="allow_network" valuePropName="checked">
            <Checkbox>构建时允许联网（apt / pip 等；默认离线 --network none）</Checkbox>
          </Form.Item>
          <Form.Item label="描述（可选）" name="description">
            <Input placeholder="这个镜像用来做什么" maxLength={500} />
          </Form.Item>
        </div>

        <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
          <button className="btn" type="button" onClick={onClose} disabled={busy}>
            取消
          </button>
          <button className="btn btn--primary" type="submit" disabled={busy || harborRegs.length === 0}>
            <BuildOutlined /> {busy ? '提交中…' : '开始构建'}
          </button>
        </div>
      </Form>
    </Modal>
  );
}

/* ------------------------------------------------------------------ */
/* 构建详情（日志）                                                     */
/* ------------------------------------------------------------------ */

function BuildDetailModal({
  build,
  onClose,
  onCancel,
  onClone,
}: {
  build: ImageBuild;
  onClose: () => void;
  onCancel: () => void;
  onClone: () => void;
}) {
  const active = ACTIVE.includes(build.status);
  return (
    <Modal open title={`构建详情 · ${build.name}`} onCancel={onClose} footer={null} width={860} destroyOnClose>
      <div className="build-meta">
        <div className="build-meta__item">
          <span className="k">状态</span>
          <span className="v">
            {buildStatusChip(build.status)}
            {active ? <span className="muted"> · 每 2.5 秒刷新</span> : null}
          </span>
        </div>
        <div className="build-meta__item">
          <span className="k">目标</span>
          <span className="v mono">
            {build.repository}:{build.tag}
          </span>
        </div>
        <div className="build-meta__item">
          <span className="k">基础镜像</span>
          <span className="v mono">{build.base_image_ref}</span>
        </div>
        <div className="build-meta__item">
          <span className="k">产物</span>
          <span className="v">
            {build.image_name} · v{build.version}
            {build.allow_network ? ' · 允许联网' : ' · 离线构建'}
          </span>
        </div>
        <div className="build-meta__item">
          <span className="k">时间</span>
          <span className="v mono">
            {fmtTime(build.created_at)} · 用时 {durationText(build)}
          </span>
        </div>
        {build.digest ? (
          <div className="build-meta__item">
            <span className="k">产物摘要</span>
            <span className="v mono">
              {build.digest} · {fmtSize(build.size_bytes)}
            </span>
          </div>
        ) : null}
        {build.error ? (
          <div className="build-meta__item">
            <span className="k">错误</span>
            <span className="v" style={{ color: 'var(--uc-color-error-ink)' }}>
              {build.error}
            </span>
          </div>
        ) : null}
      </div>

      <pre className="build-log" aria-label="构建日志">
        {build.log || '（暂无日志）'}
      </pre>

      <div className="doc-editor__foot">
        {active ? (
          <button className="btn btn--danger" type="button" onClick={onCancel}>
            取消构建
          </button>
        ) : (
          <button className="btn" type="button" onClick={onClone}>
            再次构建（相同参数）
          </button>
        )}
        {build.status === 'succeeded' ? (
          <Link className="btn btn--primary" to="/images" onClick={onClose}>
            去镜像发布
          </Link>
        ) : null}
        <button className="btn" type="button" onClick={onClose}>
          关闭
        </button>
      </div>
    </Modal>
  );
}
