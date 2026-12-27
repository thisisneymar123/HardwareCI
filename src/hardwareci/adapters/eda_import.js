// Runs only in a selected, live user window. Never open, select, save or close a design here.
const args = __CLI__.args;
const projects = eda.dmt_Project;
const files = eda.sys_FileManager;
const digest = async bytes => Array.from(new Uint8Array(
    await globalThis.crypto.subtle.digest("SHA-256", bytes)
), b => b.toString(16).padStart(2, "0")).join("");
const identity = async () => {
    const user = await eda.sys_Environment.getUserInfo();
    if (!user?.uuid) return null;
    const current = await projects.getCurrentProjectInfo();
    return {account: await digest(new TextEncoder().encode(user.uuid)), current: current?.uuid || ""};
};
const same = (a, b) => a && b && a.account === b.account && a.current === b.current;
const scope = await identity().catch(() => null);
if (!scope) return {error: "login"};
if (args.scope && !same(scope, args.scope)) return {error: "changed"};

function project(raw, id) {
    if (!raw || raw.uuid !== id || !raw.friendlyName || (raw.itemType && raw.itemType !== "Project"))
        return null;
    return {id, title: raw.friendlyName, team: raw.teamUuid || "", folder: raw.folderUuid || ""};
}
async function lookup(id) {
    if (id === scope.current) return project(await projects.getCurrentProjectInfo(), id);
    return project(await projects.getProjectInfo(id), id);
}
async function directory() {
    if (args.lookup) {
        const found = await lookup(args.lookup).catch(() => null);
        return found ? {rows: [found], matched: true} : {error: "missing"};
    }
    let teams = [], folders = [], ids = [], partial = false;
    try {
        const all = await eda.dmt_Team.getAllTeamsInfo();
        teams = all.filter(t => t.uuid && t.name).map(t => ({id: t.uuid, name: t.name}));
    } catch { partial = true; }
    const active = scope.current ? await lookup(scope.current) : null;
    const team = args.team || teams.find(t => t.id === active?.team)?.id || teams[0]?.id;
    if (team && !teams.some(t => t.id === team)) return {error: "changed"};
    if (team) {
        // Some clients cannot enumerate folders. A UUID lookup remains available.
        try {
            const keys = await eda.dmt_Folder.getAllFoldersUuid(team);
            for (const id of keys.slice(0, 100)) {
                const f = await eda.dmt_Folder.getFolderInfo(id);
                if (f?.uuid === id && f.name) folders.push({id, name: f.name, owner: f.teamUuid});
                else partial = true;
            }
            partial ||= keys.length > folders.length;
        } catch { partial = true; }
        if (args.folder && !folders.some(f => f.id === args.folder)) return {error: "changed"};
        try {
            ids = args.folder ? await projects.getAllProjectsUuid(undefined, args.folder)
                : await projects.getAllProjectsUuid(team);
        } catch { partial = true; }
    }
    if (!Array.isArray(ids)) { partial = true; ids = []; }
    if (!args.team && !args.folder && active) ids = [scope.current, ...ids];
    ids = [...new Set(ids)];
    const folder = folders.find(f => f.id === args.folder);
    const offset = args.offset || 0, end = Math.min(offset + 40, ids.length);
    const rows = [];
    for (const id of ids.slice(offset, end)) {
        try {
            const p = id === scope.current ? active : await lookup(id);
            // Invalid folder queries can silently return the team's entire tree.
            if (p && (!args.folder || (p.folder === args.folder && (!folder?.owner || p.team === folder.owner))))
                rows.push(p);
            else partial = true;
        } catch { partial = true; }
    }
    return {teams, team, folders, rows, offset, end, total: ids.length, partial};
}
async function download() {
    const expected = args.project;
    const matches = p => p && ["id", "team", "folder", "title"].every(k => p[k] === expected[k]);
    if (!matches(await lookup(expected.id).catch(() => null))) return {error: "changed"};
    const local = expected.id === scope.current && expected.id.length === 64;
    let file;
    try {
        file = local ? await files.getProjectFile("HardwareCI", undefined, "epro2")
            : await files.getProjectFileByProjectUuid(expected.id, "HardwareCI", undefined, "epro2");
    } catch { return {error: "download"}; }
    if (!file?.size) return {error: "download"};
    if (file.size > args.limit) return {error: "size"};
    if ((await files.extractProjectInfo(file))?.title !== expected.title) return {error: "mismatch"};
    if (!matches(await lookup(expected.id).catch(() => null)) || !same(scope, await identity())) return {error: "changed"};
    const bytes = new Uint8Array(await file.arrayBuffer());
    const result = {project: expected, size: file.size, sha256: await digest(bytes),
        method: local ? "getProjectFile" : "getProjectFileByProjectUuid"};
    if (bytes.length <= args.inline) {
        const chunks = [];
        for (let i = 0; i < bytes.length; i += 32768)
            chunks.push(String.fromCharCode(...bytes.subarray(i, i + 32768)));
        result.data = btoa(chunks.join(""));
    } else {
        // The native CLI has a result ceiling. Only write a fresh server-generated path.
        try {
            if (!await eda.sys_FileSystem.saveFileToFileSystem(args.output, file)) return {error: "write"};
        } catch { return {error: "write"}; }
    }
    return result;
}
const result = args.project ? await download() : await directory();
if (!same(scope, await identity())) return {error: "changed"};
return {scope, ...result};
