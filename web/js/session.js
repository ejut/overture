/** Who is signed in. Mutated by app.js; read by views to hide controls a viewer cannot use. */
export const session = {
    user: null,
    authEnabled: true,
    get canWrite() {
        return this.user?.role === "admin";
    },
};
