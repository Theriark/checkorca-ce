/** A small radiogroup of cards (icon, word, one line), drawn like the kind
 *  picker of the channel drawer: arrow keys move and select, Tab leaves. */
import type { LucideIcon } from 'lucide-react';
import { useId, useRef, type KeyboardEvent } from 'react';

import '../features.css';

export interface Choice<V extends string> {
  readonly value: V;
  readonly label: string;
  readonly lead: string;
  readonly icon: LucideIcon;
}

export interface ChoicePickerProps<V extends string> {
  readonly label: string;
  readonly choices: readonly Choice<V>[];
  readonly value: V;
  readonly onChange: (value: V) => void;
  readonly disabled?: boolean;
}

export function ChoicePicker<V extends string>({ label, choices, value, onChange, disabled = false }: ChoicePickerProps<V>) {
  const labelId = useId();
  const refs = useRef(new Map<V, HTMLButtonElement>());
  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const last = choices.length - 1;
    const next =
      event.key === 'ArrowRight' || event.key === 'ArrowDown'
        ? (index + 1) % choices.length
        : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
          ? (index - 1 + choices.length) % choices.length
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? last
              : null;
    if (next === null) {
      return;
    }
    event.preventDefault();
    const choice = choices[next];
    if (choice) {
      onChange(choice.value);
      refs.current.get(choice.value)?.focus();
    }
  };
  return (
    <div className="co-field">
      <span className="co-field__label" id={labelId}>
        {label}
      </span>
      <div className="co-kindpicker" role="radiogroup" aria-labelledby={labelId}>
        {choices.map((choice, index) => {
          const Icon = choice.icon;
          const selected = choice.value === value;
          return (
            <button
              key={choice.value}
              ref={(node) => {
                if (node) {
                  refs.current.set(choice.value, node);
                } else {
                  refs.current.delete(choice.value);
                }
              }}
              type="button"
              role="radio"
              aria-checked={selected}
              tabIndex={selected ? 0 : -1}
              className={selected ? 'co-kindpicker__option co-kindpicker__option--selected' : 'co-kindpicker__option'}
              disabled={disabled}
              onClick={() => onChange(choice.value)}
              onKeyDown={(event) => onKeyDown(event, index)}
            >
              <span className="co-kindpicker__icon" aria-hidden="true">
                <Icon size={18} strokeWidth={1.75} />
              </span>
              <span className="co-kindpicker__text">
                <span className="co-kindpicker__label">{choice.label}</span>
                <span className="co-kindpicker__lead">{choice.lead}</span>
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
