"""Options page cards (frontend/js/security.js, system.js) run in Node."""

from tests.js_runner import run_scenario


def test_a_slow_answer_does_not_put_another_folder_in_the_delete_dialog():
    """Dialog opened on folder A (slow disk), closed, opened on B: A's late contents must not show,
    nor A's kind of confirmation (a folder without password hides the password field)."""
    out = run_scenario(r"""
    const contents = {};
    const folders = [
        { id: "a", name: "Alpha", path: "D:/a", exists: true, current: false },
        { id: "b", name: "Bravo", path: "D:/b", exists: true, current: false },
    ];
    const page = makePage({
        fetch: async (url) => ({ ok: true, status: 200,
            json: async () => (url === "/security/status" ? { folder_count: 2, folder_id: "z" } : {}) }),
        folderPicker: { attach: () => ({}) },
        newMoneyFolders: { showFolderName() {}, formatDay: () => "" },
        api: {
            listFolders: async () => ({ ok: true, status: 200, body: { folders } }),
            folderContents: (id) => (contents[id] = deferred()).promise,
            getBackupLocation: async () => ({ data_dir: "D:/x", keyfile_path: "D:/x/k" }),
        },
    });
    page.byId("security-folder-delete-export").closest = () => ({});
    page.load(`${JS}/ui.js`);
    page.load(`${JS}/security.js`);
    page.window.api.loadPreference = () => {};
    page.start();
    await flush();
    await page.showTab("tab-options");
    const [alpha, bravo] = page.buttons(page.byId("security-folders-list"), "Supprimer définitivement");
    const body = (name, confirmation) => ({ ok: true, status: 200, body: { name, path: `D:/${name}`, confirmation,
        database: true, keyfile: true, backups: 0, imports: 0, logs: 0, foreign: [], others: [] } });
    alpha.click();
    page.byId("security-folder-delete-dialog").close();
    bravo.click();
    contents.b.resolve(body("Bravo", "password"));
    await flush();
    contents.a.resolve(body("Alpha", "name"));
    await flush();
    const shown = page.byId("security-folder-delete-contents").textContent;
    return { bravo: shown.includes("Bravo"), alpha: shown.includes("Alpha"),
        passwordHidden: page.byId("security-folder-delete-password-field").hidden };
    """)
    assert out == {"bravo": True, "alpha": False, "passwordHidden": False}


def test_nothing_to_clean_says_the_named_backups_are_not_counted():
    """C-141: "Rien à nettoyer : 10 sauvegarde(s) automatique(s)" while the list showed more."""
    out = run_scenario(r"""
    const page = makePage({ api: { pruneBackups: async () => ({ kept: 10, deleted: [], deleted_bytes: 0 }), loadPreference() {} } });
    page.load(`${JS}/ui.js`);
    page.load(`${JS}/system.js`);
    page.byId("backup-prune-keep").value = "10";
    await page.window.pruneBackups(page.byId("backup-prune-button"));
    return page.byId("backup-status").textContent;
    """)
    assert out == ("Rien à nettoyer : 10 sauvegardes automatiques gardées. "
                   "Les sauvegardes nommées ne sont ni comptées ni supprimées.")
