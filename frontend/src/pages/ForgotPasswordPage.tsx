import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Mail, ArrowLeft, Lock } from "lucide-react";

import { useReducedMotion } from "../hooks/useReducedMotion";
import AnimatedBackground from "../components/common/AnimatedBackground";
import { forgotPassword } from "../services/authService";

export default function ForgotPasswordPage() {
  const navigate = useNavigate();
  const reducedMotion = useReducedMotion();

  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [sent, setSent] = useState(false);

  const containerVariants = {
    initial: { opacity: 0 },
    animate: { opacity: 1, transition: { staggerChildren: 0.1, delayChildren: 0.2 } },
  };

  const itemVariants = {
    initial: { opacity: 0, y: 20 },
    animate: { opacity: 1, y: 0 },
    transition: { duration: 0.4, ease: "easeOut" },
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setError("");

    try {
      await forgotPassword({ email });
      // Always show generic success regardless of account existence
      setSent(true);
    } catch {
      // Generic message - never reveal account existence
      setError("Unable to process your request. Please try again later.");
    } finally {
      setLoading(false);
    }
  };

  if (sent) {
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
              <Lock
                size={60}
                className="mx-auto text-emerald-500"
              />
              <h1 className="mt-4 text-4xl font-bold text-white">
                Reset Email Sent
              </h1>
              <p className="mt-2 text-slate-400">
                If an account exists for this email address, you will receive
                a password reset link.
              </p>
            </div>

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
                  {error}
                </motion.div>
              )}
            </AnimatePresence>

            <motion.button
              key="back"
              type="button"
              onClick={() => navigate("/login")}
              className="w-full rounded-lg bg-gradient-to-r from-cyan-500 to-blue-600 py-3 font-semibold text-white shadow-lg shadow-cyan-500/20 transition-shadow duration-300 disabled:bg-slate-700 disabled:bg-none disabled:shadow-none disabled:cursor-not-allowed"
            >
              Back to Login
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
            <Mail
              size={60}
              className="mx-auto text-blue-500"
            />
            <h1 className="mt-4 text-4xl font-bold text-white">
              Forgot Password
            </h1>
            <p className="mt-2 text-slate-400">
              Enter your email to receive a password reset link
            </p>
          </div>

          {/* Email */}
          <motion.div className="relative mb-6" variants={itemVariants}>
            <motion.div
              className="absolute left-4 top-4 text-slate-400"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ delay: 0.1 }}
            >
              <Mail size={18} />
            </motion.div>

            <motion.input
              type="email"
              placeholder="Email Address"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="w-full rounded-lg border border-slate-700 bg-slate-800 py-3 pl-11 pr-4 text-white outline-none transition-colors focus:border-blue-500"
              whileFocus={reducedMotion ? {} : { scale: 1.01 }}
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.2, delay: 0.1 }}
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
            {loading ? "Sending..." : "Send Reset Link"}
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
