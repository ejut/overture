/** Who is signed in. Mutated by app.js. Every signed-in user can edit, so `canWrite` is just "signed in" (kept for the views that hide controls while nobody is). */
export const session = {
    user: null,
    authEnabled: true,
    demo: false, // the public demo (set from /auth/status)
    get canWrite() {
        return Boolean(this.user);
    },
};
