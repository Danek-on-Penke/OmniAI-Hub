/** Custom Liquid Glass select control replacing native browser <select> elements. */

import { Check, ChevronDown } from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
} from "react";
import { createPortal } from "react-dom";

export interface GlassSelectOption<T extends string = string> {
  value: T;
  label: string;
  description?: string;
  disabled?: boolean;
}

interface GlassSelectProps<T extends string = string> {
  value: T;
  onChange: (value: T) => void;
  options: ReadonlyArray<GlassSelectOption<T>>;
  ariaLabel?: string;
  id?: string;
  title?: string;
  placeholder?: string;
  disabled?: boolean;
  size?: "xs" | "sm" | "md";
  align?: "left" | "right";
  className?: string;
  menuClassName?: string;
}

const SIZE_CLASSES: Record<NonNullable<GlassSelectProps["size"]>, string> = {
  xs: "rounded-full px-2.5 py-0.5 text-[11px] gap-1",
  sm: "rounded-xl px-2.5 py-1.5 text-xs gap-1.5",
  md: "rounded-xl px-3 py-2 text-xs gap-2",
};

interface PopoverCoords {
  top: number;
  left: number;
  width: number;
  openUpward: boolean;
}

export function GlassSelect<T extends string = string>({
  value,
  onChange,
  options,
  ariaLabel,
  id,
  title,
  placeholder = "Выберите...",
  disabled = false,
  size = "sm",
  align = "left",
  className = "",
  menuClassName = "",
}: GlassSelectProps<T>) {
  const [open, setOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(0);
  const [coords, setCoords] = useState<PopoverCoords | null>(null);

  const generatedId = useId();
  const controlId = id ?? `glass-select-${generatedId}`;
  const listboxId = `${controlId}-listbox`;

  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const menuRef = useRef<HTMLDivElement | null>(null);

  const selectedOption = options.find((opt) => opt.value === value);

  const updateCoords = useCallback(() => {
    const trigger = triggerRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const estimatedHeight = Math.min(280, Math.max(84, options.length * 40 + 16));
    const spaceBelow = window.innerHeight - rect.bottom;
    const openUpward = spaceBelow < estimatedHeight && rect.top > estimatedHeight;
    const minMenuWidth = Math.max(rect.width, 190);
    const maxAllowedLeft = Math.max(8, window.innerWidth - minMenuWidth - 8);
    const rawLeft =
      align === "right" ? rect.right - minMenuWidth : rect.left;
    const clampedLeft = Math.min(Math.max(8, rawLeft), maxAllowedLeft);

    setCoords({
      top: openUpward ? rect.top - 6 : rect.bottom + 6,
      left: clampedLeft,
      width: minMenuWidth,
      openUpward,
    });
  }, [align, options.length]);

  const closeMenu = useCallback((returnFocus = false) => {
    setOpen(false);
    if (returnFocus) {
      window.requestAnimationFrame(() => triggerRef.current?.focus());
    }
  }, []);

  const openMenu = useCallback(() => {
    if (disabled || options.length === 0) return;
    const currentIdx = options.findIndex(
      (opt) => opt.value === value && !opt.disabled,
    );
    const fallbackIdx = options.findIndex((opt) => !opt.disabled);
    setHighlightedIndex(currentIdx >= 0 ? currentIdx : Math.max(0, fallbackIdx));
    updateCoords();
    setOpen(true);
  }, [disabled, options, updateCoords, value]);

  useLayoutEffect(() => {
    if (!open) return;
    updateCoords();
  }, [open, updateCoords]);

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        triggerRef.current?.contains(target) ||
        menuRef.current?.contains(target)
      ) {
        return;
      }
      closeMenu(false);
    };
    const handleReposition = () => updateCoords();
    document.addEventListener("mousedown", handlePointerDown);
    window.addEventListener("resize", handleReposition, { passive: true });
    window.addEventListener("scroll", handleReposition, {
      capture: true,
      passive: true,
    });
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, { capture: true });
    };
  }, [closeMenu, open, updateCoords]);

  const moveHighlight = (delta: number) => {
    if (options.length === 0) return;
    for (let step = 1; step <= options.length; step++) {
      const next = (highlightedIndex + delta * step + options.length) % options.length;
      if (!options[next]?.disabled) {
        setHighlightedIndex(next);
        return;
      }
    }
  };

  const handleKeyDown = (e: ReactKeyboardEvent<HTMLButtonElement>) => {
    if (disabled) return;
    if (!open) {
      if (
        e.key === "ArrowDown" ||
        e.key === "ArrowUp" ||
        e.key === "Enter" ||
        e.key === " "
      ) {
        e.preventDefault();
        openMenu();
      }
      return;
    }

    if (e.key === "Escape") {
      e.preventDefault();
      closeMenu(true);
    } else if (e.key === "Tab") {
      closeMenu(false);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      moveHighlight(1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      moveHighlight(-1);
    } else if (e.key === "Home") {
      e.preventDefault();
      const first = options.findIndex((opt) => !opt.disabled);
      if (first >= 0) setHighlightedIndex(first);
    } else if (e.key === "End") {
      e.preventDefault();
      for (let i = options.length - 1; i >= 0; i--) {
        if (!options[i]?.disabled) {
          setHighlightedIndex(i);
          break;
        }
      }
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      const chosen = options[highlightedIndex];
      if (chosen && !chosen.disabled) {
        onChange(chosen.value);
        closeMenu(true);
      }
    }
  };

  return (
    <>
      <button
        ref={triggerRef}
        id={controlId}
        type="button"
        disabled={disabled}
        title={title}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listboxId : undefined}
        onClick={() => (open ? closeMenu(false) : openMenu())}
        onKeyDown={handleKeyDown}
        className={`glass-input tactile-btn inline-flex items-center justify-between text-left font-medium text-hub-text focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#B56840]/35 disabled:cursor-not-allowed disabled:opacity-50 ${
          SIZE_CLASSES[size]
        } ${open ? "border-[#B56840]/65" : ""} ${className}`}
      >
        <span className="min-w-0 truncate">
          {selectedOption ? selectedOption.label : placeholder}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-[#685F57] transition-transform duration-150 ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>

      {open &&
        coords &&
        createPortal(
          <div
            ref={menuRef}
            id={listboxId}
            role="listbox"
            aria-label={ariaLabel ?? placeholder}
            style={{
              position: "fixed",
              top: coords.top,
              left: coords.left,
              minWidth: coords.width,
              maxWidth: "min(340px, calc(100vw - 16px))",
              transform: coords.openUpward ? "translateY(-100%)" : undefined,
            }}
            className={`glass-model-popover z-[120] max-h-64 overflow-y-auto rounded-2xl p-1.5 text-hub-text ${menuClassName}`}
          >
            <div className="space-y-0.5">
              {options.map((opt, idx) => {
                const isSelected = opt.value === value;
                const isHighlighted = idx === highlightedIndex;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="option"
                    aria-selected={isSelected}
                    disabled={opt.disabled}
                    onMouseEnter={() => {
                      if (!opt.disabled) setHighlightedIndex(idx);
                    }}
                    onClick={() => {
                      if (opt.disabled) return;
                      onChange(opt.value);
                      closeMenu(true);
                    }}
                    className={`flex w-full items-center justify-between gap-2.5 rounded-xl px-2.5 py-1.5 text-left text-xs transition ${
                      opt.disabled
                        ? "cursor-not-allowed opacity-45"
                        : isSelected
                          ? "border border-[#B56840]/35 bg-[rgba(181,104,64,0.14)] font-medium text-[#1C1917]"
                          : isHighlighted
                            ? "bg-white/80 text-[#1C1917] ring-1 ring-[#B56840]/30"
                            : "text-[#1C1917] hover:bg-white/65"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="truncate">{opt.label}</div>
                      {opt.description && (
                        <div className="truncate text-[11px] text-[#685F57]">
                          {opt.description}
                        </div>
                      )}
                    </div>
                    {isSelected && (
                      <Check className="h-3.5 w-3.5 shrink-0 text-[#8C4A28]" />
                    )}
                  </button>
                );
              })}
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
