import type { HTMLAttributes, ReactNode } from "react";

/** Card container: white surface, border, large radius, soft shadow. */
export function Card({ className, children, ...rest }: HTMLAttributes<HTMLDivElement>) {
  return (
    <div {...rest} className={className ? `card ${className}` : "card"}>
      {children}
    </div>
  );
}

export function CardHeader({ children, actions }: { children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="card__header">
      <div>{typeof children === "string" ? <h2 className="card__title">{children}</h2> : children}</div>
      {actions ? <div className="cluster">{actions}</div> : null}
    </div>
  );
}

export function CardTitle({ children }: { children: ReactNode }) {
  return <h2 className="card__title">{children}</h2>;
}

export function CardContent({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={className ? `card__body ${className}` : "card__body"}>{children}</div>;
}
