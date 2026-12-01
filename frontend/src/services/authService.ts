import api from "./api";
import type {
  LoginData,
  LoginResponse,
  ForgotPasswordData,
  ForgotPasswordResponse,
  ResetPasswordResponse,
} from "../types/auth";

// Re-export types for consumers
export type {
  LoginData,
  LoginResponse,
};

// ======================================
// Login
// ======================================

export async function loginUser(
  data: LoginData
): Promise<LoginResponse> {
  const response = await api.post<LoginResponse>(
    "/auth/login",
    data
  );
  return response.data;
}

// ======================================
// Register
// ======================================

export interface RegisterData {
  name: string;
  email: string;
  password: string;
  role: string;
}

export async function registerUser(
  data: RegisterData
) {
  const response = await api.post(
    "/auth/register",
    data
  );
  return response.data;
}

// ======================================
// Refresh Token
// ======================================

export interface RefreshTokenRequest {
  refresh_token?: string; // Optional - will use cookie if not provided
}

export async function refreshAccessToken(
  data: RefreshTokenRequest = {}
): Promise<LoginResponse> {
  const response = await api.post<LoginResponse>(
    "/auth/refresh",
    data
  );
  return response.data;
}

// ======================================
// Logout
// ======================================

export async function logoutUser(): Promise<void> {
  await api.post("/auth/logout");
}

// ======================================
// Forgot Password
// ======================================

export async function forgotPassword(
  data: ForgotPasswordData
): Promise<ForgotPasswordResponse> {
  const response = await api.post<ForgotPasswordResponse>(
    "/auth/forgot-password",
    data
  );
  return response.data;
}

// ======================================
// Reset Password
// ======================================

export interface ResetPasswordData {
  token: string;
  new_password: string;
}

export async function resetPassword(
  data: ResetPasswordData
): Promise<ResetPasswordResponse> {
  const response = await api.post<ResetPasswordResponse>(
    "/auth/reset-password",
    data
  );
  return response.data;
}