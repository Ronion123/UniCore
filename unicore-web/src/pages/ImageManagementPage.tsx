import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { App, Input, Modal, Select } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { api, API_BASE } from '../api/client';
import type { ImageOut, ImageVersion, RegistryArtifact, RegistryItem, TemplateOut } from '../api/types';
import { Chip, Empty, LoadingBlock, PageHead } from '../components/ui';
import { useAsync } from '../hooks/useAsync';
import { fmtSize, fmtTimeShort, shortDigest } from '../utils/format';
import { ImageModal, ImageVersionModal, ImageVersionsModal } from './ImagesPage';

type Base = { code: string; name: string };
type RemoteRow = { registry: RegistryItem; repository: string; artifact?: RegistryArtifact; tag?: string; error?: string };
type Match = { image: ImageOut; version: ImageVersion };

export default function ImageManagementPage() {
  const { message, modal } = App.useApp();
  const registries = useAsync<{ items: RegistryItem[] }>(() => api.get('/registries'), []);
  const images = useAsync<{ items: ImageOut[] }>(() => api.get('/images'), []);
  const templates = useAsync<{ items: TemplateOut[] }>(() => api.get('/templates'), []);
  const bases = useAsync<{ items: Base[] }>(() => api.get('/workshop/bases'), []);
  const archived = useAsync<{ items: ImageOut[] }>(() => api.get('/images/archived'), []);
  const [registryId, setRegistryId] = useState('all');
  const [repoFilter, setRepoFilter] = useState('all');
  const [keyword, setKeyword] = useState('');
  const [filter, setFilter] = useState('all');
  const [refresh, setRefresh] = useState(0);
  const [rows, setRows] = useState<RemoteRow[]>([]);
  const [errors, setErrors] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [importRow, setImportRow] = useState<RemoteRow | null>(null);
  const [importName, setImportName] = useState('');
  const [importVersion, setImportVersion] = useState('');
  const [busy, setBusy] = useState(false);
  const [versionsId, setVersionsId] = useState<string | null>(null);
  const [editVersion, setEditVersion] = useState<{ image: ImageOut; version: ImageVersion | null } | null>(null);
  const [editImage, setEditImage] = useState<ImageOut | null>(null);
  const [deleteRow, setDeleteRow] = useState<RemoteRow | null>(null);
  const [deleteStep, setDeleteStep] = useState<2 | 3>(2);
  const [confirmName, setConfirmName] = useState('');
  const [harborUser, setHarborUser] = useState('');
  const [harborPassword, setHarborPassword] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const configs = registries.data?.items || [];
  const local = images.data?.items || [];

  useEffect(() => {
    if (!registries.data) return;
    let cancelled = false;
    setLoading(true);
    setRows([]);
    setErrors([]);
    const selected = registries.data.items.filter(r => r.status === 'active' && (registryId === 'all' || r.id === registryId));
    async function load() {
      const collected: RemoteRow[] = [];
      const failures: string[] = [];
      for (const registry of selected) {
        let repositories: string[];
        try {
          const data = await api.get<{ repositories: string[] }>(`/registries/${encodeURIComponent(registry.id)}/repositories`, { limit: 1000 });
          repositories = data.repositories || [];
          if (repositories.length >= 1000) failures.push(`${registry.name}：仓库列表达到 1000 条上限，请缩小仓库范围。`);
        } catch (e) {
          failures.push(`${registry.name}：${(e as Error).message}`);
          continue;
        }
        for (let i = 0; i < repositories.length; i += 4) {
          await Promise.all(repositories.slice(i, i + 4).map(async repository => {
            try {
              if (registry.type === 'harbor') {
                const artifacts = await api.get<RegistryArtifact[]>(`/registries/${encodeURIComponent(registry.id)}/artifacts`, { repository });
                for (const artifact of artifacts) collected.push({ registry, repository, artifact });
                if (artifacts.length >= 500) failures.push(`${repository}：制品列表达到 500 条上限。`);
                if (!artifacts.length) collected.push({ registry, repository });
              } else {
                const result = await api.get<{ tags: string[] }>(`/registries/${encodeURIComponent(registry.id)}/tags`, { repository });
                for (const tag of result.tags || []) collected.push({ registry, repository, tag });
                if (!result.tags?.length) collected.push({ registry, repository });
              }
            } catch (e) { collected.push({ registry, repository, error: (e as Error).message }); }
          }));
          if (cancelled) return;
        }
      }
      if (!cancelled) {
        collected.sort((a, b) => a.registry.name.localeCompare(b.registry.name) || a.repository.localeCompare(b.repository) ||
          (a.artifact?.digest || a.tag || '').localeCompare(b.artifact?.digest || b.tag || ''));
        setRows(collected); setErrors(failures); setLoading(false);
      }
    }
    void load();
    return () => { cancelled = true; };
  }, [registries.data, registryId, refresh]);

  const matches = (row: RemoteRow): Match[] => local.flatMap(image => image.versions
    .filter(v => v.registry_id === row.registry.id && v.repository === row.repository &&
      (row.artifact ? v.digest === row.artifact.digest || v.extras?.index_digest === row.artifact.digest : false))
    .map(version => ({ image, version })));
  const allVersions = local.flatMap(image => image.versions.map(version => ({ image, version })));
  const unmatched = allVersions.filter(({ version }) =>
    (registryId === 'all' || version.registry_id === registryId) &&
    !rows.some(row => matches(row).some(m => m.version.id === version.id)));
  const repoOptions = useMemo(() => Array.from(new Set(rows.map(r => r.repository))).sort(), [rows]);
  const linkedTemplates = (match: Match) => templates.data?.items.filter(t =>
    t.releases.some(release => release.image_version_id === match.version.id)) || [];
  const eligible = (match: Match) => {
    const template = templates.data?.items.find(t => t.status === 'published' && t.latest_release?.image_version_id === match.version.id &&
      bases.data?.items.some(b => b.code === t.code));
    return template?.code;
  };
  const query = keyword.trim().toLowerCase();
  const filtered = rows.filter(row => {
    const found = matches(row);
    if (repoFilter !== 'all' && repoFilter !== row.repository) return false;
    if (filter === 'registered' && !found.length) return false;
    if (filter === 'unregistered' && (found.length || row.error || !row.artifact || images.error || images.loading)) return false;
    if (filter === 'published' && !found.some(m => m.version.status === 'published')) return false;
    return !query || [row.repository, row.artifact?.digest, row.tag, ...(row.artifact?.tags || []), ...found.map(m => m.image.name)].join(' ').toLowerCase().includes(query);
  });
  const showUnmatched = unmatched.filter(({ image, version }) => {
    if (repoFilter !== 'all' && repoFilter !== version.repository) return false;
    if (filter === 'unregistered' || (filter === 'published' && version.status !== 'published')) return false;
    return !query || `${image.name} ${version.repository || ''} ${version.version} ${version.digest || ''}`.toLowerCase().includes(query);
  });
  const emptyImages = local.filter(image => !image.versions.length && registryId === 'all' && repoFilter === 'all' &&
    filter !== 'unregistered' && (filter !== 'published' || image.status === 'published') &&
    (!query || image.name.toLowerCase().includes(query)));
  const versionImage = local.find(i => i.id === versionsId);
  function reload() { images.reload(); templates.reload(); bases.reload(); archived.reload(); setRefresh(v => v + 1); }
  function unregister(image: ImageOut) {
    modal.confirm({ title: '解除镜像登记', content: `解除「${image.name}」的平台注册？Harbor 制品与历史记录将保留。所有版本需先停用，且不得存在有效引用。`,
      okText: '解除登记', onOk: async () => {
        try { await api.del(`/images/${encodeURIComponent(image.id)}`); message.success('已解除登记'); reload(); }
        catch (e) { message.error((e as Error).message); }
      } });
  }
  async function doImport() {
    if (!importRow) return;
    const ref = importRow.tag || importRow.artifact?.tags[0] || importRow.artifact?.digest;
    if (!ref) return;
    setBusy(true);
    try {
      const result = await api.post<{ reused: boolean }>(`/registries/${encodeURIComponent(importRow.registry.id)}/import`, {
        repository: importRow.repository, tag: ref, expected_digest: importRow.artifact?.digest,
        image_name: importName.trim() || null, version: importVersion.trim() || null,
      });
      message.success(result.reused ? '该制品已登记' : '已登记为草稿镜像版本，请完成适配和验证');
      setImportRow(null); reload();
    } catch (e) { message.error((e as Error).message); }
    finally { setBusy(false); }
  }

  function closeDelete() {
    setDeleteRow(null); setDeleteStep(2); setConfirmName(''); setHarborUser(''); setHarborPassword('');
  }
  async function doDelete() {
    if (!deleteRow || confirmName !== deleteRow.repository) return;
    if (deleteStep === 2) { setDeleteStep(3); return; }
    if (window.location.protocol !== 'https:' || API_BASE !== window.location.origin) {
      message.error('请输入密码前，请从平台 HTTPS 管理入口访问'); return;
    }
    if (!harborUser.trim() || !harborPassword) { message.error('请输入有删除权限的 Harbor 账号和密码'); return; }
    setDeleting(true);
    try {
      await api.post(`/registries/${encodeURIComponent(deleteRow.registry.id)}/${deleteRow.artifact ? 'artifacts/delete' : 'repositories/delete-empty'}`, {
        repository: deleteRow.repository, ...(deleteRow.artifact ? { digest: deleteRow.artifact.digest, expected_tags: deleteRow.artifact.tags } : {}), confirm_name: confirmName,
        username: harborUser.trim(), password: harborPassword,
      });
      closeDelete(); message.success(deleteRow.artifact ? 'Harbor 制品已删除' : 'Harbor 空仓库已删除'); reload();
    } catch (e) { setHarborPassword(''); message.error((e as Error).message); }
    finally { setDeleting(false); }
  }

  return <>
    <PageHead title="镜像列表" subtitle="查看仓库制品及平台登记状态。已适配的环境可在实训环境工坊继续定制。"
      actions={<><button className="btn btn--sm" onClick={() => setShowArchived(true)}>已解除登记</button><Link className="btn btn--sm" to="/image-management/config">镜像配置</Link><button className="btn btn--sm" onClick={reload}><ReloadOutlined /> 刷新</button></>} />
    {[registries.error, images.error, templates.error, bases.error, ...errors].filter(Boolean).map((error, i) => <div className="uc-alert" key={i}>查询失败：{error}</div>)}
    <div className="toolbar" style={{ flexWrap: 'wrap', gap: 10 }}>
      <Select aria-label="镜像仓库" style={{ width: 190 }} value={registryId} onChange={v => { setRegistryId(v); setRepoFilter('all'); }}
        options={[{ value: 'all', label: '全部仓库配置' }, ...configs.map(r => ({ value: r.id, label: `${r.name}${r.status !== 'active' ? '（已停用）' : ''}` }))]} />
      <Select aria-label="仓库路径" showSearch style={{ width: 240 }} value={repoFilter} onChange={setRepoFilter}
        options={[{ value: 'all', label: '全部镜像仓库' }, ...repoOptions.map(r => ({ value: r, label: r }))]} />
      <Input aria-label="搜索镜像" placeholder="搜索名称、仓库、标签或摘要" value={keyword} onChange={e => setKeyword(e.target.value)} style={{ width: 270 }} />
      <Select aria-label="登记状态" style={{ width: 130 }} value={filter} onChange={setFilter} options={[
        { value: 'all', label: '全部状态' }, { value: 'registered', label: '已登记' },
        { value: 'unregistered', label: '未登记' }, { value: 'published', label: '已发布' },
      ]} />
    </div>
    {loading || images.loading ? <LoadingBlock text="正在读取镜像仓库与平台版本…" /> : null}
    <div className="panel"><div className="table-wrap"><table className="table list-table" style={{ tableLayout: 'fixed', minWidth: 960 }}>
      <colgroup><col style={{ width: '25%' }} /><col style={{ width: '15%' }} /><col style={{ width: '11%' }} /><col style={{ width: '14%' }} /><col style={{ width: '15%' }} /><col style={{ width: '20%' }} /></colgroup>
      <thead><tr><th>镜像 / 仓库</th><th>标签 / 摘要</th><th>大小 / 推送时间</th><th>平台状态</th><th>关联环境</th><th>操作</th></tr></thead>
      <tbody>
      {filtered.map((row, i) => {
        const found = matches(row);
        return <tr key={`${row.registry.id}-${row.repository}-${row.artifact?.digest || row.tag || i}`}>
          <td style={{ overflowWrap: 'anywhere' }}><strong>{found[0]?.image.name || row.repository.split('/').pop()}</strong><div className="muted">{row.registry.name} · {row.repository}</div></td>
          <td>{row.error ? <span className="muted">读取失败</span> : <>{(row.artifact?.tags || (row.tag ? [row.tag] : [])).join('、') || '无标签'}<div className="mono muted" title={row.artifact?.digest}>{row.artifact ? shortDigest(row.artifact.digest) : '摘要未读取'}</div></>}</td>
          <td>{fmtSize(row.artifact?.size_bytes)}<div className="muted">{fmtTimeShort(row.artifact?.pushed_at)}</div></td>
          <td>{row.error ? <Chip tone="bad">查询失败</Chip> : found.length ? found.map(m => <div key={m.version.id} title={`v${m.version.version}`} style={{ maxWidth: '100%', overflow: 'hidden', textOverflow: 'ellipsis' }}><Chip tone={m.version.status === 'published' ? 'ok' : ''}>v{m.version.version} · {m.version.status === 'published' ? '已发布' : m.version.status === 'draft' ? '草稿' : '已停用'}</Chip></div>) : images.error || images.loading ? <Chip>登记状态未知</Chip> : row.artifact ? <Chip>未登记</Chip> : row.tag ? <Chip>摘要待核实</Chip> : <Chip>空仓库</Chip>}</td>
          <td>{found.map(m => <div key={m.version.id}>
            {templates.error || bases.error ? '关联状态未知' : linkedTemplates(m).map(t => t.name).join('、') || '未关联模板'}
            {eligible(m) ? <div className="muted">可继续定制</div> : null}
          </div>)}{row.error ? <span title={row.error}>{row.error}</span> : null}</td>
          <td>{found.map(m => <span key={m.version.id} style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 4 }}><button className="btn btn--sm" onClick={() => setVersionsId(m.image.id)}>版本管理</button><button className="btn btn--sm" onClick={() => setEditImage(m.image)}>编辑</button><button className="btn btn--sm" onClick={() => unregister(m.image)}>解除登记</button>{eligible(m) ? <Link className="btn btn--sm" to={`/workshop?base=${encodeURIComponent(eligible(m)!)}`}>继续定制</Link> : null}</span>)}
            {!found.length && !row.error && !images.error && !images.loading && (row.artifact || row.tag) ? <button className="btn btn--sm" onClick={() => { setImportRow(row); setImportName(''); setImportVersion(''); }}>登记</button> : null}{' '}
            {row.registry.type === 'harbor' && row.artifact && !row.error ? <button className="btn btn--sm btn--danger"
              disabled={!!found.length || !!images.error || images.loading}
              title={found.length ? '已登记镜像受到保护，不能从 Harbor 删除' : undefined}
              onClick={() => { setDeleteRow(row); setDeleteStep(2); setConfirmName(''); setHarborUser(''); setHarborPassword(''); }}>删除制品</button> : null}
            {row.registry.type === 'harbor' && !row.artifact && !row.tag && !row.error ? <button className="btn btn--sm btn--danger" onClick={() => { setDeleteRow(row); setDeleteStep(2); setConfirmName(''); setHarborUser(''); setHarborPassword(''); }}>删除空仓库</button> : null}</td>
        </tr>;
      })}
      {showUnmatched.map(({ image, version }) => <tr key={version.id}>
        <td style={{ overflowWrap: 'anywhere' }}><strong>{image.name}</strong><div className="muted">{version.repository || '手工登记'}</div></td>
        <td>v{version.version}<div className="mono muted">{version.digest ? shortDigest(version.digest) : '无摘要'}</div></td>
        <td>{fmtSize(version.size_bytes)}</td>
        <td><Chip>已登记 · {version.status === 'published' ? '已发布' : version.status === 'draft' ? '草稿' : '已停用'}</Chip></td>
        <td className="muted">{loading || errors.length || registries.error || rows.some(r => r.repository === version.repository && r.error) ? '仓库状态未知' : '未在本次仓库查询中匹配'}</td>
        <td><button className="btn btn--sm" onClick={() => setVersionsId(image.id)}>版本管理</button>{' '}<button className="btn btn--sm" onClick={() => setEditImage(image)}>编辑</button>{' '}<button className="btn btn--sm" onClick={() => unregister(image)}>解除登记</button></td>
      </tr>)}
      {emptyImages.map(image => <tr key={image.id}>
        <td><strong>{image.name}</strong><div className="muted">尚无版本</div></td><td>—</td><td>—</td>
        <td><Chip>已登记</Chip></td><td className="muted">未关联模板</td>
        <td><button className="btn btn--sm" onClick={() => setVersionsId(image.id)}>版本管理</button>{' '}
          <button className="btn btn--sm" onClick={() => setEditImage(image)}>编辑</button>{' '}<button className="btn btn--sm" onClick={() => unregister(image)}>解除登记</button></td>
      </tr>)}
      </tbody></table></div>
      {!loading && !filtered.length && !showUnmatched.length && !emptyImages.length ? <Empty title="没有匹配的镜像" hint="请检查仓库配置或调整筛选条件。" /> : null}
    </div>
    <p className="muted" style={{ marginTop: 12 }}>仓库列表展示的是本次查询结果；登记、验证和发布状态由平台维护。外部制品登记后需完成适配，才能用于实训。</p>
    <Modal open={!!importRow} title="登记镜像版本" onCancel={() => setImportRow(null)} onOk={doImport} confirmLoading={busy} okText="登记为草稿" cancelText="取消" destroyOnClose>
      <p>{importRow?.repository} · {importRow?.tag || importRow?.artifact?.tags.join('、') || '无标签'}</p>
      <p className="mono muted">{importRow?.artifact?.digest || '将从仓库解析摘要'}</p>
      <p>登记只创建平台草稿，不能证明镜像已适配教学环境。</p>
      <label>平台镜像名称（可选）</label><Input value={importName} onChange={e => setImportName(e.target.value)} placeholder="默认使用仓库名称" />
      <label>平台版本号（可选）</label><Input value={importVersion} onChange={e => setImportVersion(e.target.value)} placeholder="默认使用标签" maxLength={40} />
    </Modal>
    <Modal open={showArchived} title="已解除登记的镜像" onCancel={() => setShowArchived(false)} footer={null}>
      {archived.error ? <div className="uc-alert">{archived.error}</div> : null}
      {(archived.data?.items || []).map(image => <div key={image.id} style={{ display: 'flex', justifyContent: 'space-between', padding: 8 }}>
        <span>{image.name}</span><button className="btn btn--sm" onClick={() => modal.confirm({ title: '恢复原登记', content: `恢复「${image.name}」的历史登记？版本保持停用，恢复使用前需验证原镜像。`, okText: '恢复登记', onOk: async () => {
          try { await api.post(`/images/${encodeURIComponent(image.id)}/restore-registration`); message.success('已恢复登记，版本仍需验证后恢复'); reload(); }
          catch (e) { message.error((e as Error).message); }
        } })}>恢复登记</button></div>)}
      {!archived.loading && !archived.data?.items.length ? <p className="muted">暂无记录</p> : null}
    </Modal>
    <Modal open={!!deleteRow} title={deleteStep === 2 ? (deleteRow?.artifact ? '确认删除 Harbor 制品' : '确认删除 Harbor 空仓库') : '验证 Harbor 账号'}
      onCancel={closeDelete} onOk={doDelete} cancelText="取消" okText={deleteStep === 2 ? '下一步' : '确认删除'}
      okButtonProps={{ danger: deleteStep === 3, disabled: deleteStep === 2 ? confirmName !== deleteRow?.repository : !harborUser.trim() || !harborPassword }}
      cancelButtonProps={{ disabled: deleting }}
      confirmLoading={deleting} maskClosable={!deleting} closable={!deleting} keyboard={!deleting} destroyOnClose>
      <p>{deleteRow?.artifact ? '将从 Harbor 删除制品及其全部标签，操作无法撤销。共享镜像层的磁盘空间由 Harbor 垃圾回收处理。' : '将删除整个空仓库，操作无法撤销。请确保其他客户端没有并发推送。'}</p>
      <p><b>仓库：</b>{deleteRow?.repository}{deleteRow?.artifact ? <><br /><b>摘要：</b><span className="mono" style={{ overflowWrap: 'anywhere' }}>{deleteRow.artifact.digest}</span><br /><b>标签：</b>{deleteRow.artifact.tags.join('、') || '无标签'}</> : null}</p>
      {deleteStep === 2 ? <><p>请输入上方完整仓库路径以确认：</p>
        <Input aria-label="确认镜像名称" autoComplete="off" value={confirmName} onChange={e => setConfirmName(e.target.value)} placeholder="输入完整仓库路径" /></>
        : <><p>请输入具有该项目删除权限的 Harbor 账号和密码。密码仅用于本次验证。</p>
          <label>Harbor 账号</label><Input aria-label="Harbor 账号" autoComplete="off" value={harborUser} onChange={e => setHarborUser(e.target.value)} />
          <label>Harbor 密码</label><Input.Password aria-label="Harbor 密码" autoComplete="new-password" value={harborPassword} onChange={e => setHarborPassword(e.target.value)} /></>}
    </Modal>
    {versionImage ? <ImageVersionsModal image={versionImage} onClose={() => setVersionsId(null)} onReload={() => images.reload()}
      onNew={() => { setEditVersion({ image: versionImage, version: null }); setVersionsId(null); }}
      onEdit={version => { setEditVersion({ image: versionImage, version }); setVersionsId(null); }} /> : null}
    {editVersion ? <ImageVersionModal image={editVersion.image} version={editVersion.version} onClose={() => setEditVersion(null)}
      onDone={() => { setEditVersion(null); reload(); }} /> : null}
    {editImage ? <ImageModal image={editImage} onClose={() => setEditImage(null)} onDone={() => { setEditImage(null); reload(); }} /> : null}
  </>;
}
