import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";

export type ButtonVariant = "primary" | "outline" | "ghost" | "danger" | "danger-soft";
export type ButtonSize = "md" | "sm" | "icon";

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Marks an in-flight action: keeps the control focusable and ignores repeat presses. */
  busy?: boolean;
  icon?: ReactNode;
  /** React 19 passes refs to function components as a prop; it lands on the <button>. */
  ref?: Ref<HTMLButtonElement>;
  children?: ReactNode;
};

/** Variants that use the raised key surface and therefore get the `.bevel` highlight class. */
const RAISED_VARIANTS: ButtonVariant[] = ["primary", "outline", "danger"];

/** Standard button. Busy uses aria-busy (not disabled) so focus and hover stay put. */
export function Button({ variant = "outline", size = "md", busy = false, icon, children, className, onClick, type = "button", ...rest }: ButtonProps) {
  const classes = [
    "button",
    `button--${variant}`,
    RAISED_VARIANTS.includes(variant) ? "bevel" : "",
    size !== "md" ? `button--${size}` : "",
    className ?? "",
  ].filter(Boolean).join(" ");
  return (
    <button
      {...rest}
      type={type}
      className={classes}
      aria-busy={busy || undefined}
      onClick={(event) => {
        if (busy) {
          event.preventDefault();
          return;
        }
        onClick?.(event);
      }}
    >
      {icon}
      {children}
    </button>
  );
}
