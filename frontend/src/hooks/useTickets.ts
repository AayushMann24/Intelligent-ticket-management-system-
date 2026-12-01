import { useEffect, useState, useCallback, useRef } from "react";

import {
  getAllTickets,
  createTicket,
  updateTicket,
  deleteTicket,
  assignTicket,
  reassignTicket,
  unassignTicket,
  startWork,
  markPending,
  resolveTicket,
  reopenTicket,
  closeTicket,
  escalateTicket,
  getWorkflowActions,
  updateTicketStatus,
  type TicketPayload,
  type TicketUpdatePayload,
} from "../services/ticketService";
import { getTechnicians } from "../services/userService";

import type { Ticket, WorkflowActions } from "../types/ticket";
import type { Technician } from "../services/userService";

export default function useTickets() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Pagination state
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(0);

  // Filter state
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [ticketType, setTicketType] = useState("");

  // ===================================
  // Load Tickets (server-side pagination + filtering)
  // ===================================
  const loadTickets = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);

      const data = await getAllTickets({
        page,
        page_size: pageSize,
        status: status || undefined,
        priority: priority || undefined,
        ticket_type: ticketType || undefined,
        search: search || undefined,
        sort_by: "created_at",
        sort_order: "desc",
      });

      console.log("========== API DATA ==========");
      console.log(data);
      console.log("==============================");

      setTickets(data.items || data || []);
      setTotal(data.total ?? 0);
      setPage(data.page ?? page);
      setPageSize(data.page_size ?? pageSize);
      setTotalPages(data.total_pages ?? 0);
    } catch (err) {
      console.error("Failed to load tickets:", err);
      setError(err instanceof Error ? err.message : "Failed to load tickets");
      setTickets([]);
    } finally {
      setLoading(false);
    }
  }, [page, pageSize, search, status, priority, ticketType]);

  const hasLoadedTickets = useRef(false);
  useEffect(() => {
    if (!hasLoadedTickets.current) {
      hasLoadedTickets.current = true;
      loadTickets();
    }
  }, [loadTickets]);

  // Reset to page 1 whenever filters change.
  useEffect(() => {
    if (hasLoadedTickets.current) {
      setPage(1);
    }
  }, [search, status, priority, ticketType]);

  // ===================================
  // Create Ticket
  // ===================================
  const addTicket = async (
    ticket: TicketPayload
  ) => {
    try {
      await createTicket(ticket);
      await loadTickets();
    } catch (error) {
      console.error("Failed to create ticket:", error);
      setError(error instanceof Error ? error.message : "Failed to create ticket");
    }
  };

  // ===================================
  // Edit Ticket
  // ===================================
  const editTicket = async (
    ticketId: number,
    updatedTicket: TicketUpdatePayload
  ) => {
    try {
      await updateTicket(ticketId, updatedTicket);
      await loadTickets();
    } catch (error) {
      console.error("Failed to update ticket:", error);
      setError(error instanceof Error ? error.message : "Failed to update ticket");
    }
  };

  // ===================================
  // Delete Ticket
  // ===================================
  const removeTicket = async (
    ticketId: number
  ) => {
    try {
      await deleteTicket(ticketId);
      await loadTickets();
    } catch (error) {
      console.error("Failed to delete ticket:", error);
      setError(error instanceof Error ? error.message : "Failed to delete ticket");
    }
  };

  // ===================================
  // Assign Technician
  // ===================================
  const assignTechnician = async (
    ticketId: number,
    technicianId: number
  ) => {
    try {
      await assignTicket(ticketId, technicianId);
      await loadTickets();
    } catch (error) {
      console.error("Assignment failed:", error);
      setError(error instanceof Error ? error.message : "Assignment failed");
    }
  };

  // ===================================
  // Reassign Technician
  // ===================================
  const reassignTechnician = async (
    ticketId: number,
    technicianId: number
  ) => {
    try {
      await reassignTicket(ticketId, technicianId);
      await loadTickets();
    } catch (error) {
      console.error("Reassignment failed:", error);
      setError(error instanceof Error ? error.message : "Reassignment failed");
    }
  };

  // ===================================
  // Unassign Ticket
  // ===================================
  const unassignTechnician = async (
    ticketId: number
  ) => {
    try {
      await unassignTicket(ticketId);
      await loadTickets();
    } catch (error) {
      console.error("Unassignment failed:", error);
      setError(error instanceof Error ? error.message : "Unassignment failed");
    }
  };

  // ===================================
  // Start Work
  // ===================================
  const startWorkOnTicket = async (
    ticketId: number
  ) => {
    try {
      await startWork(ticketId);
      await loadTickets();
    } catch (error) {
      console.error("Start work failed:", error);
      setError(error instanceof Error ? error.message : "Start work failed");
    }
  };

  // ===================================
  // Mark Pending
  // ===================================
  const markTicketPending = async (
    ticketId: number,
    reason: string
  ) => {
    try {
      await markPending(ticketId, reason);
      await loadTickets();
    } catch (error) {
      console.error("Mark pending failed:", error);
      setError(error instanceof Error ? error.message : "Mark pending failed");
    }
  };

  // ===================================
  // Resolve Ticket
  // ===================================
  const resolveTicketAction = async (
    ticketId: number,
    resolutionSummary: string
  ) => {
    try {
      await resolveTicket(ticketId, resolutionSummary);
      await loadTickets();
    } catch (error) {
      console.error("Resolve failed:", error);
      setError(error instanceof Error ? error.message : "Resolve failed");
    }
  };

  // ===================================
  // Reopen Ticket
  // ===================================
  const reopenTicketAction = async (
    ticketId: number,
    reason?: string
  ) => {
    try {
      await reopenTicket(ticketId, reason);
      await loadTickets();
    } catch (error) {
      console.error("Reopen failed:", error);
      setError(error instanceof Error ? error.message : "Reopen failed");
    }
  };

  // ===================================
  // Close Ticket
  // ===================================
  const closeTicketAction = async (
    ticketId: number
  ) => {
    try {
      await closeTicket(ticketId);
      await loadTickets();
    } catch (error) {
      console.error("Close failed:", error);
      setError(error instanceof Error ? error.message : "Close failed");
    }
  };

  // ===================================
  // Escalate Ticket
  // ===================================
  const escalateTicketAction = async (
    ticketId: number,
    escalatedTo: number,
    escalationReason: string
  ) => {
    try {
      await escalateTicket(ticketId, escalatedTo, escalationReason);
      await loadTickets();
    } catch (error) {
      console.error("Escalate failed:", error);
      setError(error instanceof Error ? error.message : "Escalate failed");
    }
  };

  // ===================================
  // Get Workflow Actions
  // ===================================
  const fetchWorkflowActions = async (
    ticketId: number
  ): Promise<WorkflowActions> => {
    try {
      return await getWorkflowActions(ticketId);
    } catch (error) {
      console.error("Failed to fetch workflow actions:", error);
      throw error;
    }
  };

  // ===================================
  // Get Technicians
  // ===================================
  const fetchTechnicians = async (): Promise<Technician[]> => {
    try {
      return await getTechnicians();
    } catch (error) {
      console.error("Failed to fetch technicians:", error);
      return [];
    }
  };

  // ===================================
  // Update Status (Legacy)
  // ===================================
  const changeStatus = async (
    ticketId: number,
    newStatus: string
  ) => {
    try {
      await updateTicketStatus(ticketId, newStatus);
      await loadTickets();
    } catch (error) {
      console.error("Status update failed:", error);
      setError(error instanceof Error ? error.message : "Status update failed");
    }
  };

  return {
    tickets,
    loading,
    error,

    reloadTickets: loadTickets,

    addTicket,
    editTicket,
    removeTicket,

    assignTechnician,
    reassignTechnician,
    unassignTechnician,
    startWorkOnTicket,
    markTicketPending,
    resolveTicketAction,
    reopenTicketAction,
    closeTicketAction,
    escalateTicketAction,
    fetchWorkflowActions,
    fetchTechnicians,
    changeStatus,

    // Pagination
    page,
    setPage,
    pageSize,
    setPageSize,
    total,
    totalPages,

    // Filters
    search,
    setSearch,
    status,
    setStatus,
    priority,
    setPriority,
    ticketType,
    setTicketType,
  };
}
