import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { strings } from '../../strings';
import { EmptyValue } from './EmptyValue';

describe('EmptyValue', () => {
  it('shows a dash on screen and says None to a screen reader', () => {
    const { container } = render(<EmptyValue />);
    const visible = screen.getByText('—');
    expect(visible.getAttribute('aria-hidden')).toBe('true');
    expect(container.querySelector('.sr-only')?.textContent).toBe(strings.common.none);
    expect(container.firstElementChild?.className).toBe('co-cell-muted');
  });

  it('takes the muted style of the place it sits in', () => {
    const { container } = render(<EmptyValue className="co-summary__muted" />);
    expect(container.firstElementChild?.className).toBe('co-summary__muted');
  });
});
