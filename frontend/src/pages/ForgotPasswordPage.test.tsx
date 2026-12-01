import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { vi, describe, it, expect, beforeEach } from "vitest";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";

import ForgotPasswordPage from "./ForgotPasswordPage";

// Keep the page-level test focused on ForgotPassword behavior, not the app shell.
vi.mock("../layouts/MainLayout", () => ({
  default: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../services/authService", () => ({
  forgotPassword: vi.fn(),
}));

import { forgotPassword } from "../services/authService";

const mockForgotPassword = forgotPassword as ReturnType<typeof vi.fn>;

describe("ForgotPasswordPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockForgotPassword.mockResolvedValue({
      message: "If an account exists for this email, a password reset link has been sent.",
    });
  });

  it("renders the forgot password form", () => {
    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>
    );

    expect(screen.getByPlaceholderText(/Email Address/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Send Reset Link/i })).toBeInTheDocument();
    expect(screen.getByText(/Back to Login/i)).toBeInTheDocument();
  });

  it("shows generic success message regardless of account existence", async () => {
    mockForgotPassword.mockResolvedValue({
      message: "If an account exists for this email, a password reset link has been sent.",
    });

    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>
    );

    const emailInput = screen.getByPlaceholderText(/Email Address/i);
    const submitButton = screen.getByRole("button", { name: /Send Reset Link/i });

    fireEvent.change(emailInput, { target: { value: "user@example.com" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(mockForgotPassword).toHaveBeenCalledWith({ email: "user@example.com" });
    });

    await waitFor(() => {
      expect(screen.getByText(/Reset Email Sent/i)).toBeInTheDocument();
    });

    // Generic message - does not reveal whether account exists
    expect(screen.getByText(/If an account exists for this email/i)).toBeInTheDocument();
  });

  it("shows error when forgot password fails", async () => {
    mockForgotPassword.mockRejectedValue(new Error("Network error"));

    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>
    );

    const emailInput = screen.getByPlaceholderText(/Email Address/i);
    const submitButton = screen.getByRole("button", { name: /Send Reset Link/i });

    fireEvent.change(emailInput, { target: { value: "user@example.com" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(screen.getByText(/Unable to process your request/i)).toBeInTheDocument();
    });
  });

  it("does not submit with empty email", () => {
    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>
    );

    const submitButton = screen.getByRole("button", { name: /Send Reset Link/i });
    fireEvent.click(submitButton);

    expect(mockForgotPassword).not.toHaveBeenCalled();
  });

  it("renders back to login link", () => {
    render(
      <MemoryRouter>
        <ForgotPasswordPage />
      </MemoryRouter>
    );

    expect(screen.getByText(/Back to Login/i)).toBeInTheDocument();
  });
});
