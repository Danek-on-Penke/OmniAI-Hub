/** Custom copper-glass checkbox replacing native browser blue checkboxes. */

import { Check } from "lucide-react";

interface GlassCheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  ariaLabel?: string;
  title?: string;
  disabled?: boolean;
  id?: string;
  label?: string;
  description?: string;
  className?: string;
}

export function GlassCheckbox({
  checked,
  onChange,
  ariaLabel,
  title,
  disabled = false,
  id,
  label,
  description,
  className = "",
}: GlassCheckboxProps) {
  const box = (
    <span className="relative inline-flex h-4 w-4 shrink-0 items-center justify-center">
      <input
        id={id}
        type="checkbox"
        checked={checked}
        disabled={disabled}
        aria-label={ariaLabel ?? label}
        title={title}
        onChange={(e) => onChange(e.target.checked)}
        className="peer sr-only"
      />
      <span
        aria-hidden="true"
        className={`flex h-4 w-4 items-center justify-center rounded-[5px] border transition duration-150 peer-focus-visible:ring-2 peer-focus-visible:ring-[#B56840]/45 peer-disabled:opacity-50 ${
          checked
            ? "border-[#B56840] bg-gradient-to-b from-[#D9956E] to-[#B56840] text-[#1C100A] shadow-[0_2px_8px_-2px_rgba(181,104,64,0.5),inset_0_1px_0_rgba(255,236,224,0.65)]"
            : "border-[#9E8E7E]/65 bg-[#F5F1EB]/80 text-transparent shadow-[inset_0_1px_2px_rgba(38,28,24,0.12)] hover:border-[#B56840]/65"
        }`}
      >
        <Check className="h-3 w-3" strokeWidth={2.75} />
      </span>
    </span>
  );

  if (!label && !description) {
    return (
      <label
        title={title}
        className={`inline-flex items-center ${
          disabled ? "cursor-not-allowed" : "cursor-pointer"
        } ${className}`}
      >
        {box}
      </label>
    );
  }

  return (
    <label
      title={title}
      className={`inline-flex items-start gap-2.5 select-none ${
        disabled ? "cursor-not-allowed opacity-60" : "cursor-pointer"
      } ${className}`}
    >
      <span className="mt-0.5">{box}</span>
      <span className="min-w-0">
        {label && (
          <span className="block text-xs font-medium text-hub-text">
            {label}
          </span>
        )}
        {description && (
          <span className="mt-0.5 block text-[11px] leading-relaxed text-hub-textMuted">
            {description}
          </span>
        )}
      </span>
    </label>
  );
}
