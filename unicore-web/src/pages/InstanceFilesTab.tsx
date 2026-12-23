import { useRef, useState } from 'react';
import { App as AntdApp, Input, Modal } from 'antd';
import {
  DeleteOutlined,
  FileTextOutlined,
  FolderOpenOutlined,
  ReloadOutlined,
  UploadOutlined,
} from '@ant-design/icons';
import { api } from '../api/client';
import type { FileEntry, FileListOut, FileContentOut } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { Empty, LoadingBlock } from '../components/ui';
import { fmtSize, fmtTimeShort } from '../utils/format';

interface EditorState {
  path: string;
  content: string;
  sha256?: string | null;
}

export default function InstanceFilesTab({
  sessionNo,
  instanceNo,
}: {
  sessionNo: string;
  instanceNo: string;
}) {
  const { message, modal } = AntdApp.useApp();
  const [path, setPath] = useState('');
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [saving, setSaving] = useState(false);
  const [prompt, setPrompt] = useState<'mkdir' | 'new' | null>(null);
  const [promptValue, setPromptValue] = useState('');
  const [promptBusy, setPromptBusy] = useState(false);
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const uploadRef = useRef<HTMLInputElement>(null);

  const listState = useAsync<FileListOut>(
    () => api.get('/sessions/' + encodeURIComponent(sessionNo) + '/files', { path, instance_no: instanceNo }),
    [sessionNo, instanceNo, path],
  );
  const entries: FileEntry[] = listState.data?.entries || [];
  const self = '/sessions/' + encodeURIComponent(sessionNo) + '/files';

  function openDir(next: string) {
    setEditor(null);
    setPath(next);
  }

  async function viewFile(entry: FileEntry) {
    try {
      const d = await api.get<FileContentOut>(self + '/content', { path: entry.path, instance_no: instanceNo });
      setEditor({ path: d.path || entry.path, content: d.content ?? '', sha256: d.sha256 ?? null });
    } catch (err) {
      message.error((err as Error).message || '读取文件失败');
    }
  }

  async function saveFile() {
    if (!editor || saving) return;
    setSaving(true);
    try {
      const form: Record<string, string> = { content: editor.content };
      if (editor.sha256) form.expected_sha256 = editor.sha256;
      const d = await api.form<FileContentOut>(self + '/content', form, {
        method: 'PUT',
        query: { path: editor.path, instance_no: instanceNo },
      });
      setEditor((prev) => (prev ? { ...prev, sha256: d.sha256 ?? prev.sha256 } : prev));
      message.success('已保存 ' + editor.path);
      listState.reload(true);
    } catch (err) {
      message.error((err as Error).message || '保存失败');
    } finally {
      setSaving(false);
    }
  }

  function removeEntry(entry: FileEntry) {
    modal.confirm({
      title: '删除' + (entry.type === 'dir' ? '目录' : '文件'),
      content: `确认删除 ${entry.path || entry.name}？${entry.type === 'dir' ? '目录将递归删除。' : ''} 此操作不可恢复。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(self, { path: entry.path, recursive: entry.type === 'dir', instance_no: instanceNo });
          message.success('已删除 ' + entry.name);
          if (editor?.path === entry.path) setEditor(null);
          listState.reload(true);
        } catch (err) {
          message.error((err as Error).message || '删除失败');
        }
      },
    });
  }

  async function submitPrompt() {
    if (!prompt) return;
    const name = promptValue.trim();
    if (!name) {
      message.warning('请输入名称');
      return;
    }
    const target = path ? `${path}/${name}` : name;
    setPromptBusy(true);
    try {
      if (prompt === 'mkdir') {
        await api.post(self + '/mkdir', undefined, { path: target, instance_no: instanceNo });
        message.success('已创建目录 ' + target);
      } else {
        await api.form(self + '/new', { content: '' }, { query: { path: target, instance_no: instanceNo } });
        message.success('已创建文件 ' + target);
      }
      setPrompt(null);
      listState.reload(true);
    } catch (err) {
      message.error((err as Error).message || '创建失败');
    } finally {
      setPromptBusy(false);
    }
  }

  async function onUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (file.size > 4 * 1024 ** 3) {
      message.error('文件不能超过 4 GiB');
      return;
    }
    const chunkSize = 32 * 1024 ** 2;
    let chunkDir = '';
    try {
      setUploadProgress(0);
      if (file.size <= chunkSize) {
        await api.upload(self + '/upload', file, { dir_path: path, instance_no: instanceNo, overwrite: 'false' });
      } else {
        const bytes = new Uint8Array(16);
        crypto.getRandomValues(bytes);
        const uploadId = Array.from(bytes, x => x.toString(16).padStart(2, '0')).join('');
        const name = '.uc-upload-' + uploadId;
        chunkDir = path ? path + '/' + name : name;
        await api.post(self + '/mkdir', undefined, { path: chunkDir, instance_no: instanceNo });
        const count = Math.ceil(file.size / chunkSize);
        for (let i = 0; i < count; i++) {
          const part = new File([file.slice(i * chunkSize, (i + 1) * chunkSize)], String(i).padStart(6, '0') + '.part');
          await api.upload(self + '/upload', part, { dir_path: chunkDir, instance_no: instanceNo, overwrite: 'false' });
          setUploadProgress(Math.round((i + 1) * 100 / count));
        }
        await api.form(self + '/assemble', {
          dir_path: path, instance_no: instanceNo, upload_id: uploadId, filename: file.name,
          count, size: file.size,
        });
        chunkDir = '';
      }
      message.success('已上传 ' + file.name);
      listState.reload(true);
    } catch (err) {
      if (chunkDir) {
        try { await api.del(self, { path: chunkDir, instance_no: instanceNo, recursive: true }); }
        catch { /* interrupted chunks can be removed from the file list */ }
      }
      message.error((err as Error).message || '上传失败');
    } finally {
      setUploadProgress(null);
    }
  }

  const parts = path.split('/').filter(Boolean);

  return (
    <>
      <div className="toolbar" style={{ marginBottom: 10 }}>
        <div className="crumb-path">
          <button type="button" onClick={() => openDir('')}>
            /
          </button>
          {parts.map((part, idx) => {
            const acc = parts.slice(0, idx + 1).join('/');
            return (
              <span key={acc} style={{ display: 'inline-flex', alignItems: 'center', gap: 2 }}>
                <span className="sep">/</span>
                <button type="button" onClick={() => openDir(acc)}>
                  {part}
                </button>
              </span>
            );
          })}
        </div>
        <span className="spacer" />
        <input
          ref={uploadRef}
          type="file"
          style={{ display: 'none' }}
          onChange={onUpload}
        />
        <button className="btn btn--sm" type="button" disabled={uploadProgress !== null} onClick={() => uploadRef.current?.click()}>
          <UploadOutlined /> {uploadProgress === null ? '上传文件' : `上传中 ${uploadProgress}%`}
        </button>
        <button className="btn btn--sm" type="button" onClick={() => { setPromptValue(''); setPrompt('mkdir'); }}>
          新建目录
        </button>
        <button className="btn btn--sm" type="button" onClick={() => { setPromptValue(''); setPrompt('new'); }}>
          新建文本
        </button>
        <button className="btn btn--sm" type="button" onClick={() => listState.reload()}>
          <ReloadOutlined /> 刷新
        </button>
      </div>

      {listState.error ? <div className="uc-alert">{listState.error}</div> : null}

      <div className="panel" style={{ overflow: 'hidden' }}>
        {listState.loading && !listState.data ? (
          <LoadingBlock text="读取目录…" />
        ) : entries.length === 0 ? (
          <Empty title="空目录" hint="可以上传文件，或新建目录 / 文本文件。" />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>名称</th>
                  <th>类型</th>
                  <th>大小</th>
                  <th>修改时间</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {entries.map((entry) => (
                  <tr key={entry.path || entry.name}>
                    <td>
                      <span className="file-kind mono">
                        {entry.type === 'dir' ? <FolderOpenOutlined /> : <FileTextOutlined />}
                        {entry.name}
                      </span>
                    </td>
                    <td>{entry.type === 'dir' ? '目录' : '文件'}</td>
                    <td className="mono">{entry.type === 'dir' ? '—' : fmtSize(entry.size)}</td>
                    <td className="mono">{fmtTimeShort(entry.modified_at)}</td>
                    <td className="act">
                      {entry.type === 'dir' ? (
                        <button className="btn btn--sm" type="button" onClick={() => openDir(entry.path)}>
                          打开
                        </button>
                      ) : (
                        <button className="btn btn--sm" type="button" onClick={() => viewFile(entry)}>
                          查看
                        </button>
                      )}
                      <button className="btn btn--sm btn--danger" type="button" onClick={() => removeEntry(entry)}>
                        <DeleteOutlined /> 删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {editor ? (
        <div className="editor">
          <div className="panel">
            <div className="panel__hd">
              <h2>
                文件内容 · <span className="mono">{editor.path}</span>
              </h2>
              <span className="spacer" />
              <button className="btn btn--sm btn--primary" type="button" onClick={saveFile} disabled={saving}>
                {saving ? '保存中…' : '保存'}
              </button>
              <button className="btn btn--sm" type="button" onClick={() => setEditor(null)}>
                关闭
              </button>
            </div>
            <div className="panel__bd">
              <textarea
                spellCheck={false}
                value={editor.content}
                onChange={(e) => setEditor((prev) => (prev ? { ...prev, content: e.target.value } : prev))}
              />
            </div>
          </div>
        </div>
      ) : null}

      <Modal
        open={prompt !== null}
        title={prompt === 'mkdir' ? '新建目录' : '新建文本文件'}
        onCancel={() => setPrompt(null)}
        onOk={submitPrompt}
        confirmLoading={promptBusy}
        okText="创建"
      >
        <div className="hint" style={{ marginTop: 0, marginBottom: 8 }}>
          将在 <span className="mono">/{path || ''}</span> 下创建。
        </div>
        <Input
          autoFocus
          value={promptValue}
          onChange={(e) => setPromptValue(e.target.value)}
          placeholder={prompt === 'mkdir' ? '目录名' : '文件名，例如 README.md'}
          onPressEnter={submitPrompt}
        />
      </Modal>
    </>
  );
}
