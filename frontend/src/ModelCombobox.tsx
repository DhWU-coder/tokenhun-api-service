import { useEffect, useId, useMemo, useRef, useState } from "react";


interface ModelComboboxProps {
  options: string[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  ariaLabel?: string;
}


export function ModelCombobox({
  options,
  value,
  onChange,
  disabled = false,
  ariaLabel = "选择模型"
}: ModelComboboxProps) {
  const [query, setQuery] = useState(value);
  const [open, setOpen] = useState(false);
  const [highlightedIndex, setHighlightedIndex] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const listboxId = useId();

  const filteredOptions = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return options.filter((option) => option.toLowerCase().includes(normalizedQuery));
  }, [options, query]);

  useEffect(() => {
    // 外部默认模型变化时同步显示值，用户正在查询时保留当前输入。
    if (!open) setQuery(value);
  }, [open, value]);

  useEffect(() => {
    const closeOnOutsidePointer = (event: MouseEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsidePointer);
    return () => document.removeEventListener("mousedown", closeOnOutsidePointer);
  }, []);

  const selectOption = (option: string) => {
    setQuery(option);
    setOpen(false);
    setHighlightedIndex(0);
    onChange(option);
  };

  return (
    <div className="model-combobox" ref={rootRef}>
      <input
        aria-activedescendant={open && filteredOptions.length ? listboxId + "-" + highlightedIndex : undefined}
        aria-autocomplete="list"
        aria-controls={listboxId}
        aria-expanded={open}
        aria-label={ariaLabel}
        disabled={disabled}
        placeholder="输入并选择模型"
        role="combobox"
        value={query}
        onChange={(event) => {
          const nextQuery = event.target.value;
          const exactOption = options.find((option) => option.toLowerCase() === nextQuery.toLowerCase());
          setQuery(nextQuery);
          setOpen(true);
          setHighlightedIndex(0);
          onChange(exactOption || "");
        }}
        onFocus={() => setOpen(true)}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            setOpen(false);
            return;
          }
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (!open) {
              setOpen(true);
              setHighlightedIndex(0);
              return;
            }
            if (!filteredOptions.length) return;
            const direction = event.key === "ArrowDown" ? 1 : -1;
            setHighlightedIndex((current) =>
              (current + direction + filteredOptions.length) % filteredOptions.length
            );
            return;
          }
          if (event.key === "Enter" && open && filteredOptions.length) {
            event.preventDefault();
            selectOption(filteredOptions[highlightedIndex] || filteredOptions[0]);
          }
        }}
      />
      {open ? (
        <div className="model-combobox-list" id={listboxId} role="listbox">
          {filteredOptions.length ? filteredOptions.map((option, index) => (
            <button
              aria-selected={option === value}
              className={index === highlightedIndex ? "highlighted" : ""}
              id={listboxId + "-" + index}
              key={option}
              role="option"
              type="button"
              onMouseDown={(event) => {
                // 防止输入框先失焦导致下拉在 click 之前关闭。
                event.preventDefault();
              }}
              onClick={() => selectOption(option)}
              onMouseEnter={() => setHighlightedIndex(index)}
            >
              {option}
            </button>
          )) : <div className="model-combobox-empty">没有匹配模型</div>}
        </div>
      ) : null}
    </div>
  );
}
