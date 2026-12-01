import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { vi, describe, it, expect, beforeEach } from "vitest";
import { MemoryRouter } from "react-router-dom";
import type { ReactNode } from "react";

import ResetPasswordPage from "./ResetPasswordPage";

// Keep the page-level test focused on ResetPassword behavior, not the app shell.
vi.mock("../layouts/MainLayout", () => ({
  default: ({ children }: { children: ReactNode }) => <div>{children}</div>,
}));

vi.mock("../services/authService", () => ({
  resetPassword: vi.fn(),
}));

// Mock useSearchParams so we can control the token value in tests.
vi.mock("react-router-dom", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react-router-dom")>();
  return {
    ...actual,
    useSearchParams: vi.fn(),
  };
});

import { resetPassword } from "../services/authService";
import { useSearchParams } from "react-router-dom";

const mockResetPassword = resetPassword as ReturnType<typeof vi.fn>;
const mockUseSearchParams = useSearchParams as ReturnType<typeof vi.fn>;

describe("ResetPasswordPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockResetPassword.mockResolvedValue({
      message: "Your password has been reset successfully. Please log in with your new password.",
    });
    mockUseSearchParams.mockReturnValue([
      new URLSearchParams("token=valid-reset-token"),
    ] as never);
  });

  const renderWithToken = (token = "valid-reset-token") =>
    render(
      <MemoryRouter>
        <ResetPasswordPage />
      </MemoryRouter>
    );

  it("renders the reset password form", () => {
    mockUseSearchParams.mockReturnValue([
      new URLSearchParams("token=valid-reset-token"),
    ] as never);

    renderWithToken();

    expect(screen.getByPlaceholderText(/New Password/i)).toBeInTheDocument();
    expect(screen.getByPlaceholderText(/Confirm Password/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Reset Password/i })).toBeInTheDocument();
    expect(screen.getByText(/Back to Login/i)).toBeInTheDocument();
  });

  it("shows error when no token is provided", () => {
    mockUseSearchParams.mockReturnValue([new URLSearchParams("")] as never);

    render(
      <MemoryRouter>
        <ResetPasswordPage />
      </MemoryRouter>
    );

    expect(screen.getByText(/Invalid or missing reset token/i)).toBeInTheDocument();
  });

  it("validates password minimum length", async () => {
    renderWithToken();

    const newPasswordInput = screen.getByPlaceholderText(/New Password/i);
    const confirmPasswordInput = screen.getByPlaceholderText(/Confirm Password/i);
    const submitButton = screen.getByRole("button", { name: /Reset Password/i });

    fireEvent.change(newPasswordInput, { target: { value: "short" } });
    fireEvent.change(confirmPasswordInput, { target: { value: "short" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(screen.getByText(/at least 8 characters/i)).toBeInTheDocument();
    });
  });

  it("validates password match", async () => {
    renderWithToken();

    const newPasswordInput = screen.getByPlaceholderText(/New Password/i);
    const confirmPasswordInput = screen.getByPlaceholderText(/Confirm Password/i);
    const submitButton = screen.getByRole("button", { name: /Reset Password/i });

    fireEvent.change(newPasswordInput, { target: { value: "Password123!" } });
    fireEvent.change(confirmPasswordInput, { target: { value: "Different123!" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(screen.getByText(/Passwords do not match/i)).toBeInTheDocument();
    });
  });

  it("successfully resets password with valid token and matching passwords", async () => {
    renderWithToken();

    const newPasswordInput = screen.getByPlaceholderText(/New Password/i);
    const confirmPasswordInput = screen.getByPlaceholderText(/Confirm Password/i);
    const submitButton = screen.getByRole("button", { name: /Reset Password/i });

    fireEvent.change(newPasswordInput, { target: { value: "NewPassword123!" } });
    fireEvent.change(confirmPasswordInput, { target: { value: "NewPassword123!" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(mockResetPassword).toHaveBeenCalledWith({
        token: "valid-reset-token",
        new_password: "NewPassword123!",
      });
    });

    await waitFor(() => {
      expect(screen.getByText(/Password Reset/i)).toBeInTheDocument();
    });
  });

  it("shows error for invalid token", async () => {
    mockResetPassword.mockRejectedValueOnce(
      new Error("Invalid or expired password reset token.")
    );
    mockUseSearchParams.mockReturnValue([
      new URLSearchParams("token=invalid-token"),
    ] as never);

    renderWithToken("invalid-token");

    const newPasswordInput = screen.getByPlaceholderText(/New Password/i);
    const confirmPasswordInput = screen.getByPlaceholderText(/Confirm Password/i);
    const submitButton = screen.getByRole("button", { name: /Reset Password/i });

    fireEvent.change(newPasswordInput, { target: { value: "NewPassword123!" } });
    fireEvent.change(confirmPasswordInput, { target: { value: "NewPassword123!" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(screen.getByText(/Invalid or expired password reset token/i)).toBeInTheDocument();
    });
  });

  it("shows error for expired token", async () => {
    mockResetPassword.mockRejectedValueOnce(
      new Error("This password reset token has expired.")
    );
    mockUseSearchParams.mockReturnValue([
      new URLSearchParams("token=expired-token"),
    ] as never);

    renderWithToken("expired-token");

    const newPasswordInput = screen.getByPlaceholderText(/New Password/i);
    const confirmPasswordInput = screen.getByPlaceholderText(/Confirm Password/i);
    const submitButton = screen.getByRole("button", { name: /Reset Password/i });

    fireEvent.change(newPasswordInput, { target: { value: "NewPassword123!" } });
    fireEvent.change(confirmPasswordInput, { target: { value: "NewPassword123!" } });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(screen.getByText(/This password reset token has expired/i)).toBeInTheDocument();
    });
  });

  it("renders back to login link", () => {
    renderWithToken();

    expect(screen.getByText(/Back to Login/i)).toBeInTheDocument();
  });
});
