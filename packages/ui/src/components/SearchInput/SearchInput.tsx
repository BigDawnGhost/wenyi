import { forwardRef, useCallback, useRef, type InputHTMLAttributes } from "react";
import { useI18n } from "../../i18n";
import { UiIcon } from "../UiIcon/UiIcon";
import "./SearchInput.css";

export type SearchInputProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type" | "value" | "onChange"> & {
  value: string;
  onValueChange: (value: string) => void;
  /** Accessible name of the clear button; a generic "clear" label by default. */
  clearLabel?: string;
};

/**
 * Filter text field: a quiet `.input` well with a clear button pinned to its right edge.
 * The button appears only while the field holds text; clearing returns focus to the input.
 */
export const SearchInput = forwardRef<HTMLInputElement, SearchInputProps>(function SearchInput(
  { value, onValueChange, clearLabel: clearLabelProp, className, ...rest },
  ref,
) {
  const { t } = useI18n();
  const clearLabel = clearLabelProp ?? t("shell.clearInput");
  const innerRef = useRef<HTMLInputElement | null>(null);
  const setRef = useCallback(
    (node: HTMLInputElement | null) => {
      innerRef.current = node;
      if (typeof ref === "function") ref(node);
      else if (ref) ref.current = node;
    },
    [ref],
  );
  const filled = value.length > 0;

  return (
    <span className={className ? `search-input ${className}` : "search-input"} data-filled={filled ? "true" : undefined}>
      <input
        ref={setRef}
        type="search"
        {...rest}
        className="input search-input__field"
        value={value}
        onChange={(event) => onValueChange(event.target.value)}
      />
      <button
        type="button"
        className="icon-button search-input__clear"
        aria-label={clearLabel}
        title={clearLabel}
        aria-hidden={filled ? undefined : "true"}
        tabIndex={filled ? undefined : -1}
        onClick={() => {
          onValueChange("");
          innerRef.current?.focus();
        }}
      >
        <UiIcon name="x" className="icon--sm" />
      </button>
    </span>
  );
});
