import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { App as AntdApp, Form, Input, InputNumber, Modal, Select } from 'antd';
import {
  ArrowLeftOutlined,
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  PlusOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import { api } from '../api/client';
import type { GuideDoc, GuideDocBlock, GuideDocMark } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { GUIDE_IMAGES } from './guideAssets';
import { fmtTime } from '../utils/format';

type EditBlock = Record<string, any>;

interface DocForm {
  slug: string;
  title: string;
  module: string;
  summary?: string;
  sort_order: number;
  status: 'published' | 'draft';
}

/** 文档管理：手册文档的列表 / 新建 / 编辑 / 删除 / 排序（sort_order）。 */
export default function DocsManagePage() {
  const { message, modal } = AntdApp.useApp();
  const navigate = useNavigate();
  const state = useAsync<{ items: GuideDoc[] }>(() => api.get('/guide-docs'), []);
  const docs = state.data?.items || [];
  const [editing, setEditing] = useState<{ doc: GuideDoc | null } | null>(null);
  const nextOrder = useMemo(() => docs.reduce((m, d) => Math.max(m, d.sort_order), 0) + 10, [docs]);

  function remove(doc: GuideDoc) {
    modal.confirm({
      title: '删除文档',
      content: `删除《${doc.title}》？删除后「使用手册」里不再展示，不可恢复。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/guide-docs/${encodeURIComponent(doc.id)}`);
          message.success('已删除文档');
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
        title="文档管理"
        subtitle="维护平台使用手册（SOP）：新建 / 编辑 / 删除 / 排序；正文支持段落、步骤、提示与带标注的截图。"
        actions={
          <>
            <button className="btn btn--sm" type="button" onClick={() => navigate('/docs')}>
              <ArrowLeftOutlined /> 返回手册
            </button>
            <button className="btn btn--sm" type="button" onClick={() => state.reload()}>
              <ReloadOutlined /> 刷新
            </button>
            <button className="btn btn--primary" type="button" onClick={() => setEditing({ doc: null })}>
              <PlusOutlined /> 新建文档
            </button>
          </>
        }
      />

      {state.error ? <div className="uc-alert">{state.error}</div> : null}
      {state.loading && !state.data ? <LoadingBlock /> : null}

      {state.data && docs.length === 0 ? (
        <div className="panel">
          <Empty
            title="还没有文档"
            hint="新建一篇 SOP 文档，按「模块 → 步骤 → 截图 + 标注」写清楚操作流程。"
            action={
              <button className="btn btn--primary" type="button" onClick={() => setEditing({ doc: null })}>
                新建文档
              </button>
            }
          />
        </div>
      ) : null}

      {docs.length ? (
        <div className="panel">
          <div className="table-wrap">
            <table className="table list-table">
              <thead>
                <tr>
                  <th style={{ width: 70 }}>顺序</th>
                  <th>文档</th>
                  <th>模块</th>
                  <th>状态</th>
                  <th>更新时间</th>
                  <th className="th-act">操作</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr key={d.id}>
                    <td className="mono">{d.sort_order}</td>
                    <td>
                      <div className="name">
                        <b>{d.title}</b>
                        <small title={d.summary || d.slug}>
                          <span className="mono">{d.slug}</span>
                          {d.summary ? ` · ${d.summary}` : ''}
                        </small>
                      </div>
                    </td>
                    <td>
                      <Chip>{d.module || '未分类'}</Chip>
                    </td>
                    <td>
                      {d.status === 'published' ? <Chip tone="ok">已发布</Chip> : <Chip>草稿</Chip>}
                    </td>
                    <td className="mono">{fmtTime(d.updated_at)}</td>
                    <td className="act">
                      <span className="act-links">
                        <Link className="act-link" to={`/docs/${d.slug}`}>
                          查看
                        </Link>
                        <button className="act-link" type="button" onClick={() => setEditing({ doc: d })}>
                          编辑
                        </button>
                        <button
                          className="act-link act-link--danger"
                          type="button"
                          onClick={() => remove(d)}
                        >
                          删除
                        </button>
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}

      {editing ? (
        <DocEditorModal
          doc={editing.doc}
          nextOrder={nextOrder}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            state.reload();
          }}
        />
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ */
/* 文档编辑器                                                          */
/* ------------------------------------------------------------------ */

const TYPE_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'p', label: '段落' },
  { value: 'h', label: '小标题' },
  { value: 'steps', label: '步骤（有序）' },
  { value: 'note', label: '提示' },
  { value: 'code', label: '代码 / 接口示例' },
  { value: 'image', label: '截图（可标注）' },
];

function marksToText(marks?: GuideDocMark[]): string {
  return (marks || []).map((m) => `${m.x},${m.y},${m.w},${m.h},${m.text}`).join('\n');
}

function textToMarks(text: string): GuideDocMark[] {
  const out: GuideDocMark[] = [];
  for (const line of text.split('\n')) {
    const raw = line.trim();
    if (!raw) continue;
    const parts = raw.split(',');
    if (parts.length < 5) continue;
    const nums = parts.slice(0, 4).map((x) => Number(x.trim()));
    if (nums.some((n) => !Number.isFinite(n))) continue;
    const label = parts.slice(4).join(',').trim();
    if (!label) continue;
    out.push({ x: nums[0], y: nums[1], w: nums[2], h: nums[3], text: label });
  }
  return out;
}

function blockToEdit(b: GuideDocBlock): EditBlock {
  if (b.type === 'steps') return { type: 'steps', itemsText: (b.items || []).join('\n') };
  if (b.type === 'image') return { type: 'image', src: b.src, alt: b.alt || '', marksText: marksToText(b.marks) };
  return { type: b.type, text: b.text };
}

function newBlock(type: string): EditBlock {
  if (type === 'steps') return { type: 'steps', itemsText: '第一步\n第二步' };
  if (type === 'image') return { type: 'image', src: 'guide/overview.png', alt: '', marksText: '' };
  if (type === 'code') return { type: 'code', text: 'GET /api/v1/templates' };
  return { type, text: '' };
}

function editToBlock(b: EditBlock): GuideDocBlock | null {
  const type = String(b.type || 'p');
  if (type === 'p' || type === 'h' || type === 'note' || type === 'code') {
    const text = String(b.text || '').trim();
    if (!text) return null;
    return { type, text };
  }
  if (type === 'steps') {
    const items = String(b.itemsText || '')
      .split('\n')
      .map((s) => s.trim())
      .filter(Boolean);
    if (!items.length) return null;
    return { type: 'steps', items };
  }
  if (type === 'image') {
    const src = String(b.src || '').trim();
    if (!src) return null;
    return { type: 'image', src, alt: String(b.alt || '').trim(), marks: textToMarks(String(b.marksText || '')) };
  }
  return null;
}

function DocEditorModal({
  doc,
  nextOrder,
  onClose,
  onDone,
}: {
  doc: GuideDoc | null;
  nextOrder: number;
  onClose: () => void;
  onDone: () => void;
}) {
  const { message } = AntdApp.useApp();
  const [form] = Form.useForm<DocForm>();
  const [blocks, setBlocks] = useState<EditBlock[]>([]);
  const [busy, setBusy] = useState(false);
  const editing = !!doc;

  useEffect(() => {
    form.setFieldsValue({
      slug: doc?.slug || '',
      title: doc?.title || '',
      module: doc?.module || '',
      summary: doc?.summary || '',
      sort_order: doc?.sort_order ?? nextOrder,
      status: (doc?.status as 'published' | 'draft') || 'published',
    });
    setBlocks((doc?.content || []).map(blockToEdit));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc]);

  function patch(i: number, p: EditBlock) {
    setBlocks((prev) => prev.map((b, idx) => (idx === i ? { ...b, ...p } : b)));
  }

  function changeType(i: number, type: string) {
    setBlocks((prev) => prev.map((b, idx) => (idx === i ? newBlock(type) : b)));
  }

  function move(i: number, dir: -1 | 1) {
    setBlocks((prev) => {
      const j = i + dir;
      if (j < 0 || j >= prev.length) return prev;
      const next = [...prev];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  }

  async function submit() {
    let values: DocForm;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    const content = blocks.map(editToBlock).filter((x): x is GuideDocBlock => !!x);
    if (!content.length) {
      message.warning('正文至少需要一个内容块（段落 / 步骤 / 截图等）');
      return;
    }
    setBusy(true);
    try {
      const payload = {
        slug: values.slug.trim().toLowerCase(),
        title: values.title.trim(),
        module: (values.module || '').trim(),
        summary: values.summary?.trim() || null,
        sort_order: values.sort_order ?? 0,
        status: values.status,
        content,
      };
      if (doc) await api.patch(`/guide-docs/${encodeURIComponent(doc.id)}`, payload);
      else await api.post('/guide-docs', payload);
      message.success(doc ? '已保存文档' : '已新建文档');
      onDone();
    } catch (e) {
      message.error((e as Error).message || '保存失败');
    } finally {
      setBusy(false);
    }
  }

  const imageValues = (cur: string): Array<{ value: string; label: string }> => {
    const list = GUIDE_IMAGES.map((x) => ({ value: x.value, label: x.label }));
    if (cur && !list.some((x) => x.value === cur)) list.unshift({ value: cur, label: `${cur}（自定义）` });
    return list;
  };

  return (
    <Modal
      open
      title={editing ? `编辑文档 · ${doc?.title}` : '新建文档'}
      onCancel={onClose}
      footer={null}
      width={960}
      destroyOnClose
      style={{ top: 24 }}
    >
      <Form form={form} layout="vertical" onFinish={submit}>
        <div className="form-grid">
          <Form.Item label="标题" name="title" rules={[{ required: true, message: '请填写标题' }]}>
            <Input placeholder="例如：模板：新建模板与发布版本" maxLength={160} />
          </Form.Item>
          <Form.Item
            label="slug（小写字母 / 数字 / 连字符）"
            name="slug"
            rules={[
              { required: true, message: '请填写 slug' },
              { pattern: /^[a-z0-9][a-z0-9-]{1,79}$/, message: '只允许小写字母/数字/连字符，2~80 位' },
            ]}
          >
            <Input placeholder="例如：templates" maxLength={80} />
          </Form.Item>
        </div>
        <div className="form-grid form-grid--3">
          <Form.Item label="模块" name="module">
            <Input placeholder="例如：模板" maxLength={60} />
          </Form.Item>
          <Form.Item label="排序（小的在前）" name="sort_order">
            <InputNumber min={0} max={9999} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item label="状态" name="status">
            <Select
              options={[
                { value: 'published', label: '已发布（在手册中展示）' },
                { value: 'draft', label: '草稿（不展示）' },
              ]}
            />
          </Form.Item>
        </div>
        <Form.Item label="摘要（可选，显示在标题下方）" name="summary">
          <Input.TextArea rows={2} maxLength={500} />
        </Form.Item>
      </Form>

      <div className="doc-editor">
        <div className="doc-editor__hd">
          <span>正文内容（{blocks.length} 块）</span>
          <span className="muted">按顺序渲染；截图可带标注框</span>
        </div>
        {blocks.map((b, i) => (
          <div className="blk" key={i}>
            <div className="blk__bar">
              <span className="blk__idx">{i + 1}</span>
              <Select
                size="small"
                style={{ width: 150 }}
                value={b.type}
                options={TYPE_OPTIONS}
                onChange={(v) => changeType(i, v)}
              />
              <span className="spacer" />
              <button className="btn btn--sm" type="button" disabled={i === 0} onClick={() => move(i, -1)} title="上移">
                <ArrowUpOutlined />
              </button>
              <button
                className="btn btn--sm"
                type="button"
                disabled={i === blocks.length - 1}
                onClick={() => move(i, 1)}
                title="下移"
              >
                <ArrowDownOutlined />
              </button>
              <button
                className="btn btn--sm btn--danger"
                type="button"
                onClick={() => setBlocks((prev) => prev.filter((_, idx) => idx !== i))}
              >
                <DeleteOutlined /> 删除
              </button>
            </div>

            {b.type === 'p' || b.type === 'h' || b.type === 'note' || b.type === 'code' ? (
              <textarea
                className="blk__text"
                rows={b.type === 'code' ? 5 : b.type === 'p' ? 2 : 1}
                value={b.text || ''}
                placeholder={b.type === 'h' ? '小标题' : b.type === 'note' ? '提示文字' : b.type === 'code' ? '代码 / 接口示例（原样显示，等宽字体）' : '段落文字'}
                onChange={(e) => patch(i, { text: e.target.value })}
              />
            ) : null}

            {b.type === 'steps' ? (
              <textarea
                className="blk__text"
                rows={4}
                value={b.itemsText || ''}
                placeholder="每行一步，例如：&#10;点右上角「新建模板」&#10;填写 code / 名称 / 描述后提交"
                onChange={(e) => patch(i, { itemsText: e.target.value })}
              />
            ) : null}

            {b.type === 'image' ? (
              <>
                <div className="blk__row">
                  <Select
                    style={{ width: 260 }}
                    value={b.src}
                    options={imageValues(String(b.src || ''))}
                    onChange={(v) => patch(i, { src: v })}
                  />
                  <Input
                    style={{ flex: 1 }}
                    value={b.alt || ''}
                    placeholder="图片说明（无障碍 alt，可选）"
                    onChange={(e) => patch(i, { alt: e.target.value })}
                  />
                </div>
                <textarea
                  className="blk__text"
                  rows={3}
                  value={b.marksText || ''}
                  placeholder={'标注：每行一条  x,y,w,h,说明（百分比 0~100）\n13,30,22,6,点这里打开新建模板'}
                  onChange={(e) => patch(i, { marksText: e.target.value })}
                />
                <div className="blk__hint">
                  坐标是相对截图宽高的百分比：x / y 为左上角，w / h 为宽高；1~30 条标注会按顺序编号显示在截图上。
                </div>
              </>
            ) : null}
          </div>
        ))}

        <div className="blk__add">
          <span className="muted">添加内容块：</span>
          <button className="btn btn--sm" type="button" onClick={() => setBlocks((p) => [...p, newBlock('p')])}>
            <PlusOutlined /> 段落
          </button>
          <button className="btn btn--sm" type="button" onClick={() => setBlocks((p) => [...p, newBlock('h')])}>
            <PlusOutlined /> 小标题
          </button>
          <button className="btn btn--sm" type="button" onClick={() => setBlocks((p) => [...p, newBlock('steps')])}>
            <PlusOutlined /> 步骤
          </button>
          <button className="btn btn--sm" type="button" onClick={() => setBlocks((p) => [...p, newBlock('note')])}>
            <PlusOutlined /> 提示
          </button>
          <button className="btn btn--sm" type="button" onClick={() => setBlocks((p) => [...p, newBlock('code')])}>
            <PlusOutlined /> 代码块
          </button>
          <button className="btn btn--sm" type="button" onClick={() => setBlocks((p) => [...p, newBlock('image')])}>
            <PlusOutlined /> 截图
          </button>
        </div>
      </div>

      <div className="doc-editor__foot">
        <button className="btn" type="button" onClick={onClose} disabled={busy}>
          取消
        </button>
        <button className="btn btn--primary" type="button" onClick={() => void submit()} disabled={busy}>
          {busy ? '保存中…' : editing ? '保存修改' : '创建文档'}
        </button>
      </div>
    </Modal>
  );
}
