import { useState, useEffect } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Lock, ArrowLeft, CheckCircle, AlertCircle } from "lucide-react";

import { useReducedMotion } from "../hooks/useReducedMotion";
import AnimatedBackground from "../components/common/AnimatedBackground";
import { resetPassword } from "../services/authService";

export default function ResetPasswordPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const reducedMotion = useReducedMotion();

  const token = searchParams.get("token") || "";

  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [resetComplete, setResetComplete] = useState(false);

  const containerVariants = {
    initial: { opacity: 0 },
    animate: { opacity: 1, transition: { staggerChildren: 0.1, delayChildren: 0.2 } },
  };

  const itemVariants = {
    initial: { opacity: 0, y: 20 },
    animate: { opacity: 1, y: 0 },
    transition: { duration: 0.4, ease: "easeOut" },
  };

  useEffect(() => {
    if (!token) {
      setError("Invalid or missing reset token.");
    }
  }, [token]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");

    if (!token) {
      setError("Invalid or missing reset token.");
      setLoading(false);
      return;
    }

    if (!newPassword || newPassword.length < 8) {
      setError("Password must be at least 8 characters.");
      setLoading(false);
      return;
    }

    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      setLoading(false);
      return;
    }

    try {
      await resetPassword({ token, new_password: newPassword });
      setResetComplete(true);
    } catch (err: any) {
      const message =
        err.response?.data?.detail ||
        err.message ||
        "Unable to reset your password. The token may be invalid or expired.";
      setError(message);
    } finally {
      setLoading(false);
    }
  };

  if (resetComplete) {
    return (
      <motion.div
        className="relative min-h-screen overflow-hidden bg-[#05070f]"
        initial="initial"
        animate="animate"
        variants={containerVariants}
      >
        <AnimatedBackground variant="public" />

        {/* Back Button */}
        <motion.div className="p-6" variants={itemVariants}>
          <motion.button
            type="button"
            onClick={() => navigate("/login")}
            className="itms-glass flex items-center gap-2 rounded-lg px-4 py-2 text-slate-300 transition-colors hover:border-cyan-400/40 hover:text-white"
          >
            <ArrowLeft size={18} />
            Back to Login
          </motion.button>
        </motion.div>

        {/* Success Card */}
        <motion.div
          className="relative z-10 flex items-center justify-center px-6 pb-10"
          variants={itemVariants}
        >
          <motion.div
            className="itms-glass-strong w-full max-w-md rounded-2xl p-8 shadow-2xl"
            variants={containerVariants}
          >
            <div className="mb-8 text-center">
              <CheckCircle
                size={60}
                className="mx-auto text-emerald-500"
              />
              <h1 className="mt-4 text-4xl font-bold text-white">
                Password Reset
              </h1>
              <p className="mt-2 text-slate-400">
                Your password has been reset successfully. Please sign in.
              </p>
            </div>

            <motion.button
              key="back"
              type="button"
              onClick={() => navigate("/login")}
              className="w-full rounded-lg bg-gradient-to-r from-cyan-500 to-blue-600 py-3 font-semibold text-white shadow-lg shadow-cyan-500/20 transition-shadow duration-300 disabled:bg-slate-700 disabled:bg-none disabled:shadow-none disabled:cursor-not-allowed"
            >
              Go to Login
            </motion.button>
          </motion.div>
        </motion.div>
      </motion.div>
    );
  }

  return (
    <motion.div
      className="relative min-h-screen overflow-hidden bg-[#05070f]"
      initial="initial"
      animate="animate"
      variants={containerVariants}
    >
      <AnimatedBackground variant="public" />

      {/* Back Button */}
      <motion.div className="p-6" variants={itemVariants}>
        <motion.button
          type="button"
          onClick={() => navigate("/login")}
          className="itms-glass flex items-center gap-2 rounded-lg px-4 py-2 text-slate-300 transition-colors hover:border-cyan-400/40 hover:text-white"
        >
          <ArrowLeft size={18} />
          Back to Login
        </motion.button>
      </motion.div>

      {/* Form Card */}
      <motion.div
        className="relative z-10 flex items-center justify-center px-6 pb-10"
        variants={itemVariants}
      >
        <motion.form
          onSubmit={handleSubmit}
          className="itms-glass-strong w-full max-w-md rounded-2xl p-8 shadow-2xl"
          variants={containerVariants}
        >
          {/* Header */}
          <div className="mb-8 text-center">
            <Lock
              size={60}
              className="mx-auto text-blue-500"
            />
            <h1 className="mt-4 text-4xl font-bold text-white">
              Reset Password
            </h1>
            <p className="mt-2 text-slate-400">
              Create a new password for your account
            </p>
          </div>

          {/* New Password */}
          <motion.div className="relative mb-5" variants={itemVariants}>
            <motion.div
              className="absolute left-4 top-4 text-slate-400"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ delay: 0.1 }}
            >
              <Lock size={18} />
            </motion.div>

            <motion.input
              type="password"
              placeholder="New Password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
              minLength={8}
              className="w-full rounded-lg border border-slate-700 bg-slate-800 py-3 pl-11 pr-4 text-white outline-none transition-colors focus:border-blue-500"
              whileFocus={reducedMotion ? {} : { scale: 1.01 }}
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.2, delay: 0.1 }}
            />
          </motion.div>

          {/* Confirm Password */}
          <motion.div className="relative mb-6" variants={itemVariants}>
            <motion.div
              className="absolute left-4 top-4 text-slate-400"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ delay: 0.15 }}
            >
              <Lock size={18} />
            </motion.div>

            <motion.input
              type="password"
              placeholder="Confirm Password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
              minLength={8}
              className="w-full rounded-lg border border-slate-700 bg-slate-800 py-3 pl-11 pr-4 text-white outline-none transition-colors focus:border-blue-500"
              whileFocus={reducedMotion ? {} : { scale: 1.01 }}
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.2, delay: 0.15 }}
            />
          </motion.div>

          {/* Error */}
          <AnimatePresence>
            {error && (
              <motion.div
                key="error"
                className="mb-5 rounded-lg border border-red-600 bg-red-900/30 p-3 text-sm text-red-300"
                initial={{ opacity: 0, y: -10, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: -10, scale: 0.98 }}
                transition={{ duration: 0.2 }}
              >
                <AlertCircle size={16} className="mr-2" />
                {error}
              </motion.div>
            )}
          </AnimatePresence>

          {/* Submit Button */}
          <motion.button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-gradient-to-r from-cyan-500 to-blue-600 py-3 font-semibold text-white shadow-lg shadow-cyan-500/20 transition-shadow duration-300 hover:shadow-cyan-400/40 disabled:bg-slate-700 disabled:bg-none disabled:shadow-none disabled:cursor-not-allowed"
            whileHover={reducedMotion || loading ? {} : { scale: 1.02 }}
            whileTap={reducedMotion || loading ? {} : { scale: 0.98 }}
            variants={itemVariants}
          >
            {loading ? "Resetting..." : "Reset Password"}
          </motion.button>

          <motion.p className="mt-6 text-center text-slate-400" variants={itemVariants}>
            Remember your password?{" "}
            <Link
              to="/login"
              className="ml-2 font-semibold text-blue-400 hover:text-blue-300"
            >
              Sign in
            </Link>
          </motion.p>
        </motion.form>
      </motion.div>
    </motion.div>
  );
}
