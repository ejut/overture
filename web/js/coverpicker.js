import { api, qs } from "./api.js";
import { h } from "./dom.js";
import { icon } from "./icons.js";
import { openModal } from "./modal.js";

/** Covers for an album from every source that is on (see Settings): [{source, label, sha, width, height}]. */
export const fetchCovers = ({ artist, album, releaseId }) => api(`/enrich/covers${qs({ artist, album, release_id: releaseId || undefined })}`);

/**
 * A dialog of cover choices for an album: the Cover Art Archive (when the album has a MusicBrainz release), Apple
 * Music, Deezer and Fanart.tv, whichever are on. Resolves with the chosen cover's `sha`, or null when closed.
 */
export function openCoverPicker({ artist, album, releaseId }) {
    return new Promise((resolve) => {
        let chosen = null;
        const modal = openModal({ title: "Find a cover", wide: true, onClose: () => resolve(chosen) });
        const body = modal.body;
        const label = [artist, album].filter(Boolean).join(" – ");
        body.replaceChildren(
            h(
                "div",
                { class: "cover-wait" },
                h("span", { class: "act-spin" }),
                h("div", {}, h("strong", {}, `Looking for covers of “${label || "this album"}”…`), h("div", { class: "muted" }, "Asking the cover sources and downloading what they offer.")),
            ),
        );
        modal.footer.replaceChildren(h("span", { class: "spacer" }), h("button", { onclick: () => modal.close() }, "Cancel"));
        fetchCovers({ artist, album, releaseId })
            .then((found) => {
                if (!found.length) {
                    body.replaceChildren(
                        h(
                            "div",
                            { class: "match-empty" },
                            h("strong", {}, "No covers found"),
                            h(
                                "div",
                                { class: "muted" },
                                "None of the sources has a cover for this album. Other sources can be switched on under Settings → Cover art sources, or upload the image yourself.",
                            ),
                        ),
                    );
                    return;
                }
                body.replaceChildren(
                    h("p", { class: "muted cover-lede" }, "Choose one: it is put on the album at once."),
                    h(
                        "div",
                        { class: "cover-grid" },
                        ...found.map((c) =>
                            h(
                                "button",
                                {
                                    class: "cover-card",
                                    title: c.label,
                                    onclick: () => {
                                        chosen = c.sha;
                                        modal.close();
                                    },
                                },
                                h("img", { src: `/api/artwork/${c.sha}?size=256`, alt: c.label }),
                                h("span", { class: "cover-source" }, c.source),
                                h("span", { class: "muted cover-size" }, `${c.width} × ${c.height}`),
                            ),
                        ),
                    ),
                );
            })
            .catch((err) => body.replaceChildren(h("div", { class: "err pad" }, h("span", { class: "ico" }, icon("alert")), ` ${err.message}`)));
    });
}
