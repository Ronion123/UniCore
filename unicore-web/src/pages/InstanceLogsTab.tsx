import { App as AntdApp } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { api } from '../api/client';
import type { LogsOut } from '../api/types';
import { useAsync } from '../hooks/useAsync';
import { LoadingBlock } from '../components/ui';

export default function InstanceLogsTab({
  sessionNo,
  instanceNo,
}: {
  sessionNo: string;
  instanceNo: string;
}) {
  const { message } = AntdApp.useApp();
  const { data, loading, error, reload } = useAsync<LogsOut>(
    () =>
      api.get('/sessions/' + encodeURIComponent(sessionNo) + '/logs', {
        tail: 200,
        instance_no: instanceNo,
      }),
    [sessionNo, instanceNo],
  );

  return (
    <div style={{ padding: '14px 18px' }}>
      <div className="toolbar" style={{ marginBottom: 10 }}>
        <span className="muted" style={{ fontSize: 12.5 }}>
          docker logs --tail 200
        </span>
        <span className="spacer" />
        <button
          className="btn btn--sm"
          type="button"
          onClick={() => {
            reload();
            message.success('已刷新日志');
          }}
        >
          <ReloadOutlined /> 刷新日志
        </button>
      </div>

      {error ? <div className="uc-alert">{error}</div> : null}

      {loading && !data ? (
        <LoadingBlock text="读取日志…" />
      ) : (
        <div className="term">
          <div className="term__hd">
            <b>{instanceNo}</b>
            <span>docker logs --tail 200</span>
            {data?.truncated ? <span>· 已截断</span> : null}
            <span className="spacer" />
            <span>{data?.size ? `${data.size} B` : ''}</span>
          </div>
          <pre className="term__body">{data?.content || '（空）'}</pre>
        </div>
      )}
    </div>
  );
}
