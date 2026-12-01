import { renderHook, act } from '@testing-library/react';
import { vi, describe, it, expect, beforeEach } from 'vitest';

// Mock the ticket service BEFORE importing the hook
vi.mock('../services/ticketService', () => ({
  getAllTickets: vi.fn(),
  createTicket: vi.fn(),
  updateTicket: vi.fn(),
  deleteTicket: vi.fn(),
  assignTicket: vi.fn(),
  reassignTicket: vi.fn(),
  unassignTicket: vi.fn(),
  startWork: vi.fn(),
  markPending: vi.fn(),
  resolveTicket: vi.fn(),
  reopenTicket: vi.fn(),
  closeTicket: vi.fn(),
  escalateTicket: vi.fn(),
  getWorkflowActions: vi.fn(),
  updateTicketStatus: vi.fn(),
}));

import useTickets from '../hooks/useTickets';
import { getAllTickets } from '../services/ticketService';

const mockTicket = (id: number, overrides: Record<string, unknown> = {}) => ({
  id,
  title: `Ticket ${id}`,
  description: 'A test ticket',
  priority: 'Medium',
  status: 'Open',
  ticket_type: 'INCIDENT',
  created_by: 1,
  assigned_to: null,
  assigned_name: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  ai_processed: false,
  ...overrides,
});

const mockListResponse = (items: unknown[], total: number, page: number, page_size: number) => ({
  items,
  total,
  page,
  page_size,
  total_pages: Math.ceil(total / page_size),
});

describe('useTickets — pagination and filter interactions', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  describe('default pagination', () => {
    it('loads page 1 with page_size 20 by default', async () => {
      (getAllTickets as ReturnType<typeof vi.fn>).mockResolvedValue(
        mockListResponse([], 0, 1, 20)
      );

      const { result } = renderHook(() => useTickets());

      await act(async () => {
        await result.current.reloadTickets();
      });

      expect(getAllTickets).toHaveBeenCalledWith({
        page: 1,
        page_size: 20,
        status: undefined,
        priority: undefined,
        ticket_type: undefined,
        search: undefined,
        sort_by: 'created_at',
        sort_order: 'desc',
      });
      expect(result.current.page).toBe(1);
      expect(result.current.pageSize).toBe(20);
      expect(result.current.total).toBe(0);
      expect(result.current.totalPages).toBe(0);
    });

    it('exposes pagination metadata from the API', async () => {
      (getAllTickets as ReturnType<typeof vi.fn>).mockResolvedValue(
        mockListResponse([mockTicket(1)], 25, 2, 10)
      );

      const { result } = renderHook(() => useTickets());

      act(() => {
        result.current.setPage(2);
        result.current.setPageSize(10);
      });

      await act(async () => {
        await result.current.reloadTickets();
      });

      expect(result.current.page).toBe(2);
      expect(result.current.pageSize).toBe(10);
      expect(result.current.total).toBe(25);
      expect(result.current.totalPages).toBe(3);
      expect(result.current.tickets).toHaveLength(1);
    });
  });

  describe('filters forwarded to API', () => {
    it('forwards search, status, priority and ticket_type to the API', async () => {
      (getAllTickets as ReturnType<typeof vi.fn>).mockResolvedValue(
        mockListResponse([], 0, 1, 20)
      );

      const { result } = renderHook(() => useTickets());

      act(() => {
        result.current.setSearch('login');
        result.current.setStatus('Open');
        result.current.setPriority('High');
        result.current.setTicketType('SERVICE_REQUEST');
      });

      await act(async () => {
        await result.current.reloadTickets();
      });

      expect(getAllTickets).toHaveBeenCalledWith({
        page: 1,
        page_size: 20,
        status: 'Open',
        priority: 'High',
        ticket_type: 'SERVICE_REQUEST',
        search: 'login',
        sort_by: 'created_at',
        sort_order: 'desc',
      });
    });

    it('omits empty filters (sends undefined)', async () => {
      (getAllTickets as ReturnType<typeof vi.fn>).mockResolvedValue(
        mockListResponse([], 0, 1, 20)
      );

      const { result } = renderHook(() => useTickets());

      await act(async () => {
        await result.current.reloadTickets();
      });

      expect(getAllTickets).toHaveBeenCalledWith({
        page: 1,
        page_size: 20,
        status: undefined,
        priority: undefined,
        ticket_type: undefined,
        search: undefined,
        sort_by: 'created_at',
        sort_order: 'desc',
      });
    });
  });

  describe('page reset on filter change', () => {
    it('resets page to 1 when a filter changes', async () => {
      (getAllTickets as ReturnType<typeof vi.fn>).mockResolvedValue(
        mockListResponse([], 0, 1, 20)
      );

      const { result } = renderHook(() => useTickets());

      // Start on page 3
      act(() => {
        result.current.setPage(3);
      });

      // Change a filter -> page resets to 1
      act(() => {
        result.current.setStatus('Resolved');
      });

      expect(result.current.page).toBe(1);
    });
  });

  describe('loading and error states', () => {
    it('sets loading true while fetching', async () => {
      let resolvePromise: (value: unknown) => void = () => {};
      const promise = new Promise((res) => {
        resolvePromise = res;
      });
      (getAllTickets as ReturnType<typeof vi.fn>).mockReturnValue(promise);

      const { result } = renderHook(() => useTickets());

      expect(result.current.loading).toBe(true);

      act(() => {
        resolvePromise(mockListResponse([], 0, 1, 20));
      });

      await act(async () => {
        await promise;
      });

      expect(result.current.loading).toBe(false);
    });

    it('sets error state when API fails', async () => {
      (getAllTickets as ReturnType<typeof vi.fn>).mockRejectedValue(
        new Error('Network error')
      );

      const { result } = renderHook(() => useTickets());

      await act(async () => {
        await result.current.reloadTickets();
      });

      expect(result.current.loading).toBe(false);
      expect(result.current.error).toBe('Network error');
      expect(result.current.tickets).toEqual([]);
    });
  });
});
