export type {
  AuthSession,
  AuthUser,
  ProfileUpdatePayload,
  RegisterPayload,
} from "@/services/auth-service"

export {
  STORE_STORAGE_KEY,
  authHeaders,
  changePassword,
  clearSession,
  consumeOAuthTokenFromHash,
  fetchCurrentSession,
  getAuthToken,
  getStoredUser,
  getStoredUserRaw,
  googleLoginUrl,
  isBackendReachable,
  isGoogleAuthEnabled,
  login,
  logout,
  register,
  registerSessionClearHandler,
  storeSession,
  storeUser,
  subscribeAuth,
  updateProfile,
} from "@/services/auth-service"
