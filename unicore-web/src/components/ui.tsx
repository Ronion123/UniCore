import type { ReactNode } from 'react';
import type { Tone } from '../utils/format';

export function Chip({
  tone = '',
  dot,
  mono,
  children,
  title,
}: {
  tone?: Tone | string;
  dot?: boolean;
  mono?: boolean;
  children: ReactNode;
  title?: string;
}) {
  const cls = ['chip', tone ? `chip--${tone}` : '', dot ? 'chip--dot' : '', mono ? 'chip--mono' : '']
    .filter(Boolean)
    .join(' ');
  return (
    <span className={cls} title={title}>
      {children}
    </span>
  );
}

export function PageHead({
  title,
  subtitle,
  actions,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle ? <p>{subtitle}</p> : null}
      </div>
      {actions ? <div className="page-head__act">{actions}</div> : null}
    </div>
  );
}

export function Empty({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <b>{title}</b>
      {hint ? <p>{hint}</p> : null}
      {action}
    </div>
  );
}

export function LoadingBlock({ text = '加载中…' }: { text?: string }) {
  return (
    <div className="empty" style={{ padding: '28px 18px' }}>
      <span className="muted" style={{ fontSize: 13 }}>
        {text}
      </span>
    </div>
  );
}
