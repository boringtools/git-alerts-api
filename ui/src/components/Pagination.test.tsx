import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Pagination } from '@/components/Pagination';

const button = (name: string) => screen.getByRole('button', { name }) as HTMLButtonElement;

describe('Pagination', () => {
  it('renders nothing when everything fits on one page', () => {
    const { container } = render(<Pagination page={1} count={25} onPageChange={vi.fn()} />);

    expect(container.innerHTML).toBe('');
  });

  it('shows the visible range, the total and the page position', () => {
    render(<Pagination page={2} count={137} onPageChange={vi.fn()} />);

    expect(screen.getByText('Showing 26-50 of 137')).toBeTruthy();
    expect(screen.getByText('Page 2 of 6')).toBeTruthy();
  });

  it('moves one page forward and one page back', () => {
    const onPageChange = vi.fn();
    render(<Pagination page={2} count={137} onPageChange={onPageChange} />);

    fireEvent.click(button('Next'));
    fireEvent.click(button('Previous'));

    expect(onPageChange.mock.calls).toEqual([[3], [1]]);
  });

  it('disables Previous on the first page', () => {
    render(<Pagination page={1} count={137} onPageChange={vi.fn()} />);

    expect(button('Previous').disabled).toBe(true);
    expect(button('Next').disabled).toBe(false);
  });

  it('disables Next on the last page and shows the short last range', () => {
    render(<Pagination page={6} count={137} onPageChange={vi.fn()} />);

    expect(button('Next').disabled).toBe(true);
    expect(button('Previous').disabled).toBe(false);
    expect(screen.getByText('Showing 126-137 of 137')).toBeTruthy();
  });

  it('honours a custom page size', () => {
    render(<Pagination page={1} count={12} pageSize={5} onPageChange={vi.fn()} />);

    expect(screen.getByText('Showing 1-5 of 12')).toBeTruthy();
    expect(screen.getByText('Page 1 of 3')).toBeTruthy();
  });
});
