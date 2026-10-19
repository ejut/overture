export class ApiError extends Error {
    constructor(status, detail) {
        super(formatDetail(detail));
        this.status = status;
        this.detail = detail;
    }
}

function formatDetail(detail) {
    if (Array.isArray(detail)) {
        return detail.map((d) => (d.path ? `${d.path}: ${d.error}` : (d.msg ?? JSON.stringify(d)))).join("\n");
    }
    return typeof detail === "string" ? detail : JSON.stringify(detail);
}

export async function api(path, { method = "GET", body } = {}) {
    const res = await fetch(`/api${path}`, {
        method,
        // The custom header is what protects state-changing calls from cross-site requests.
        headers: {
            "x-overture-client": "1",
            ...(body ? { "content-type": "application/json" } : {}),
        },
        body: body ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) {
        let detail = res.statusText;
        try {
            detail = (await res.json()).detail ?? detail;
        } catch {
            /* not JSON */
        }
        // A 401 anywhere else means the session ended: let the app show the login screen.
        if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("overture:unauthorized"));
        throw new ApiError(res.status, detail);
    }
    return res.status === 204 ? null : res.json();
}

/** Upload a file as the raw request body (cover images). */
export async function upload(path, file) {
    const res = await fetch(`/api${path}`, {
        method: "POST",
        headers: {
            "x-overture-client": "1",
            "content-type": file.type || "application/octet-stream",
        },
        body: file,
    });
    if (!res.ok) {
        let detail = res.statusText;
        try {
            detail = (await res.json()).detail ?? detail;
        } catch {
            /* not JSON */
        }
        throw new ApiError(res.status, detail);
    }
    return res.json();
}

export const qs = (params) => {
    const p = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v != null && v !== "") p.set(k, v);
    const s = p.toString();
    return s ? `?${s}` : "";
};
