import { useEffect, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { App as AntdApp } from 'antd';
import { ArrowLeftOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { AccessOut, SessionDetail } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { useOverviewStore } from '../store/overview';
import { Empty, LoadingBlock } from '../components/ui';
import InstanceFilesTab from './InstanceFilesTab';
import InstanceLogsTab from './InstanceLogsTab';
import {
  ACCESS_LABEL,
  RUNTIME_CLASS,
  SESSION_STATUS,
  fmtMem,
  fmtSpec,
  fmtTime,
  instStatusText,
  instStatusTone,
} from '../utils/format';

type TabKey = 'info' | 'access' | 'files' | 'logs';

function tabFromQuery(): TabKey {
  const t = new URLSearchParams(window.location.search).get('tab');
  return t === 'access' || t === 'files' || t === 'logs' ? t : 'info';
}

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: 'info', label: '概览' },
  { key: 'access', label: '入口' },
  { key: 'files', label: '文件' },
  { key: 'logs', label: '日志' },
];

export default function InstanceDetailPage() {
  const { sessionNo = '', instanceNo = '' } = useParams();
  const navigate = useNavigate();
  const { message, modal } = AntdApp.useApp();
  const [tab, setTab] = useState<TabKey>(tabFromQuery);
  const [access, setAccess] = useState<{ url: string; kind: string } | null>(null);
  const [accessLoading, setAccessLoading] = useState(false);
  const [busyOp, setBusyOp] = useState('');
  const agentBase = useOverviewStore((s) => s.data?.agent_base) || '';

  const { data: session, loading, error, reload } = useAsync<SessionDetail>(
    () => api.get('/sessions/' + encodeURIComponent(sessionNo)),
    [sessionNo],
    { pollMs: 4000 },
  );

  const inst = session?.instances.find((i) => i.instance_no === instanceNo) || session?.instances[0];

  useEffect(() => {
    setTab(tabFromQuery());
    setAccess(null);
  }, [sessionNo, instanceNo]);

  if (loading && !session) {
    return <LoadingBlock text="加载实例详情…" />;
  }
  if (!session || !inst) {
    return (
      <div className="panel">
        <Empty
          title={error ? '加载失败' : '找不到该实例'}
          hint={error || '会话可能已被释放，或实例编号已变化。'}
          action={
            <button className="btn" type="button" onClick={() => navigate('/instances')}>
              返回实例列表
            </button>
          }
        />
      </div>
    );
  }

  const accessMode = inst.access_mode || 'vnc';
  const accessPort = inst.access_port ?? (accessMode === 'http' ? 8080 : accessMode === 'vnc' ? 6901 : undefined);
  const active = ['running', 'starting', 'creating'].includes(inst.status);
  const canStart = ['stopped', 'failed'].includes(inst.status);
  const entryKind = access?.kind || (accessMode === 'http' ? 'web' : 'desktop');

  async function change(op: 'start' | 'stop' | 'restart') {
    setBusyOp(op);
    try {
      await api.post(`/sessions/${encodeURIComponent(sessionNo)}/${op}`);
      message.success(
        (op === 'start' ? '已启动 ' : op === 'stop' ? '已停止 ' : '已重启 ') + sessionNo,
      );
      reload();
    } catch (err) {
      message.error((err as Error).message || '操作失败');
    } finally {
      setBusyOp('');
    }
  }

  function confirmDelete() {
    modal.confirm({
      title: '释放会话',
      content: (
        <div>
          <p style={{ margin: '0 0 8px' }}>
            释放会话 <span className="mono">{sessionNo}</span>（实例 {inst?.instance_no}）？
          </p>
          <p className="hint" style={{ margin: 0 }}>
            容器会被删除，工作区数据默认保留；操作会写入审计事件。
          </p>
        </div>
      ),
      okText: '释放会话',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api.del(`/sessions/${encodeURIComponent(sessionNo)}`, { purge_workspace: false });
          message.success('已释放 ' + sessionNo);
          navigate('/instances');
        } catch (err) {
          message.error((err as Error).message || '释放失败');
        }
      },
    });
  }

  async function issueAccess() {
    if (accessLoading) return;
    setAccessLoading(true);
    try {
      const d = await api.post<AccessOut & { entries?: Array<{ url: string }> }>(
        `/sessions/${encodeURIComponent(sessionNo)}/access`,
        undefined,
        { instance_no: instanceNo },
      );
      let url = d.url || d.entries?.[0]?.url || '';
      if (url.startsWith('/') && agentBase) url = agentBase.replace(/\/$/, '') + url;
      setAccess({ url, kind: d.kind || entryKind });
      if (url) window.open(url, '_blank', 'noopener');
      message.success('已签发访问入口（15 分钟内有效）');
    } catch (err) {
      message.error((err as Error).message || '获取入口失败');
    } finally {
      setAccessLoading(false);
    }
  }

  const sessionMeta = SESSION_STATUS[session.status] || [session.status, ''];
  const accessTitle = accessMode === 'http' ? '网页' : accessMode === 'vnc' ? 'VNC 桌面' : '无入口';

  return (
    <>
      <button className="back" type="button" onClick={() => navigate('/instances')}>
        <ArrowLeftOutlined /> 返回实例
      </button>

      <div className="detail-head">
        <div>
          <h1>
            {inst.instance_no}
            {inst.name ? ` · ${inst.name}` : ''}
          </h1>
          <p>
            会话 {session.session_no} · 外部用户 {session.external_user_id} · 模板 {session.template_code || '—'}
          </p>
        </div>
        <div className="detail-head__chips">
          <span className={`chip${instStatusTone(inst.status) ? ` chip--${instStatusTone(inst.status)}` : ''} chip--dot`}>
            {instStatusText(inst.status)}
          </span>
          <span className="chip">{fmtSpec(inst.cpu, inst.memory_mb)}</span>
        </div>
      </div>

      {error ? <div className="uc-alert">{error}</div> : null}

      <div className="panel">
        <div className="tabs" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={tab === t.key}
              className={tab === t.key ? 'is-on' : ''}
              onClick={() => setTab(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {tab === 'info' ? (
          <div className="panel__bd">
            <div className="grid-2">
              <div>
                <h2 className="section-title">配置</h2>
                <dl className="dl">
                  <dt>实例</dt>
                  <dd className="mono">{inst.instance_no}</dd>
                  <dt>名称</dt>
                  <dd>{inst.name || '—'}</dd>
                  <dt>状态</dt>
                  <dd>{instStatusText(inst.status)}</dd>
                  <dt>会话</dt>
                  <dd>
                    <span className="mono">{session.session_no}</span> · {sessionMeta[0]}
                  </dd>
                  <dt>运行时</dt>
                  <dd>
                    {inst.runtime_type} · {RUNTIME_CLASS[inst.runtime_class] || inst.runtime_class}
                  </dd>
                  <dt>规格</dt>
                  <dd>
                    {inst.cpu} 核 / {fmtMem(inst.memory_mb)}
                  </dd>
                  <dt>节点</dt>
                  <dd>{inst.node_id || '单机（直连 Agent）'}</dd>
                  <dt>外部用户</dt>
                  <dd>{session.external_user_id}</dd>
                  <dt>模板</dt>
                  <dd>{session.template_code || '—'}</dd>
                  <dt>入口</dt>
                  <dd>
                    <span className={`chip${accessMode === 'http' ? ' chip--info' : ''}`}>{accessTitle}</span>
                    {accessPort ? <span className="mono" style={{ marginLeft: 6 }}>:{accessPort}</span> : null}
                  </dd>
                  <dt>创建时间</dt>
                  <dd>{fmtTime(session.created_at)}</dd>
                  <dt>启动时间</dt>
                  <dd>{fmtTime(inst.started_at)}</dd>
                  <dt>到期时间</dt>
                  <dd>{fmtTime(session.expires_at)}</dd>
                  {inst.last_error ? (
                    <>
                      <dt>最近错误</dt>
                      <dd style={{ color: 'var(--uc-color-error-ink)' }}>{inst.last_error}</dd>
                    </>
                  ) : null}
                </dl>
              </div>
              <div>
                <h2 className="section-title">操作</h2>
                <div className="action-row">
                  {active ? (
                    <button className="btn" type="button" disabled={busyOp !== ''} onClick={() => change('stop')}>
                      {busyOp === 'stop' ? '停止中…' : '停止'}
                    </button>
                  ) : null}
                  {canStart ? (
                    <button className="btn" type="button" disabled={busyOp !== ''} onClick={() => change('start')}>
                      {busyOp === 'start' ? '启动中…' : '启动'}
                    </button>
                  ) : null}
                  <button className="btn" type="button" disabled={busyOp !== ''} onClick={() => change('restart')}>
                    {busyOp === 'restart' ? '重启中…' : '重启'}
                  </button>
                  <button className="btn btn--danger" type="button" onClick={confirmDelete}>
                    释放会话
                  </button>
                </div>
                <p className="hint">停止保留容器与工作区；释放会删除容器、默认保留工作区数据。</p>

                <h2 className="section-title" style={{ marginTop: 22 }}>
                  访问入口
                </h2>
                {accessMode === 'none' ? (
                  <p className="hint" style={{ marginTop: 0 }}>
                    该实例没有可进入的入口（无头实例）。
                  </p>
                ) : (
                  <>
                    <p className="hint" style={{ marginTop: 0 }}>
                      访问入口使用短时票据（默认 15 分钟有效），由控制面签发；
                      {accessMode === 'http' ? '网页由 Agent 反代提供。' : '桌面由 Agent 反代提供。'}
                    </p>
                    <div className="action-row">
                      <button
                        className="btn btn--primary"
                        type="button"
                        disabled={accessLoading || inst.status !== 'running'}
                        onClick={issueAccess}
                      >
                        {accessLoading ? '签发中…' : `获取入口并打开${accessTitle === '网页' ? '网页' : '桌面'}`}
                      </button>
                    </div>
                    {access?.url ? (
                      <div className="live-url mono" style={{ wordBreak: 'break-all', marginTop: 10 }}>
                        {access.url}
                      </div>
                    ) : null}
                    {inst.status !== 'running' ? (
                      <p className="hint">实例未运行，请先启动。</p>
                    ) : null}
                  </>
                )}
              </div>
            </div>
          </div>
        ) : null}

        {tab === 'access' ? (
          <div className="panel__bd">
            <h2 className="section-title">访问入口</h2>
            {accessMode === 'none' ? (
              <p className="hint" style={{ marginTop: 0 }}>
                该实例没有可进入的入口（access_mode = none）：它是无头实例，没有桌面或网页入口。
              </p>
            ) : (
              <>
                <p className="hint" style={{ marginTop: 0 }}>
                  入口类型：<b>{accessTitle}</b>
                  {accessPort ? <span className="mono">（端口 {accessPort}）</span> : null}。
                  每次「获取入口」都会签发一张短期票据 URL（默认 15 分钟），可直接在浏览器打开；
                  过期后重新获取。
                </p>
                <div className="action-row" style={{ marginTop: 12 }}>
                  <button
                    className="btn btn--primary"
                    type="button"
                    disabled={accessLoading || inst.status !== 'running'}
                    onClick={issueAccess}
                  >
                    {accessLoading ? '签发中…' : `获取入口并打开${accessTitle === '网页' ? '网页' : '桌面'}`}
                  </button>
                </div>
                {access?.url ? (
                  <div className="panel" style={{ marginTop: 14, padding: '10px 14px', wordBreak: 'break-all' }}>
                    <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
                      最近签发的入口（票据有效期 15 分钟）
                    </div>
                    <span className="mono">{access.url}</span>
                  </div>
                ) : null}
                {inst.status !== 'running' ? (
                  <p className="hint">实例未运行，请先启动。</p>
                ) : null}
              </>
            )}
          </div>
        ) : null}

        {tab === 'files' ? <InstanceFilesTab sessionNo={sessionNo} instanceNo={instanceNo} /> : null}
        {tab === 'logs' ? <InstanceLogsTab sessionNo={sessionNo} instanceNo={instanceNo} /> : null}
      </div>
    </>
  );
}
