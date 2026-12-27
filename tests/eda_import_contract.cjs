// Exercise the actual editor script's control flow with a restricted fake API. No CLI or board.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {createHash, webcrypto} = require("node:crypto");
if (!globalThis.crypto) globalThis.crypto = webcrypto;
const AsyncFunction = Object.getPrototypeOf(async function() {}).constructor;
const run = new AsyncFunction("eda", "__CLI__", fs.readFileSync(
    path.join(__dirname, "../src/hardwareci/adapters/eda_import.js"), "utf8"));

async function main() {
    const active = "a".repeat(32), selected = "b".repeat(32);
    const team = "team-path";
    const item = id => ({uuid: id, itemType: "Project", friendlyName: id === active ? "Active" : "Selected",
        teamUuid: "hash-not-team-path", folderUuid: id === selected ? "sub" : ""});
    let user = "user", current = active, renamed = false, deny = false, switchDuringRead = false;
    let transfers = 0, writes = 0;
    const content = new Blob(["not real EDA data"]);
    const api = {
        sys_Environment: {getUserInfo: async () => user && {uuid: user}},
        dmt_Team: {getAllTeamsInfo: async () => [{uuid: team, name: "Team"}]},
        dmt_Folder: {
            getAllFoldersUuid: async () => ["sub"],
            getFolderInfo: async id => ({uuid: id, name: "Subfolder", teamUuid: "hash-not-team-path"}),
        },
        dmt_Project: {
            getCurrentProjectInfo: async () => item(current),
            getAllProjectsUuid: async (t, folder) => {
                assert.ok(t === team || (!t && folder === "sub"));
                return [active, selected]; // Deliberately overbroad even for a subfolder.
            },
            getProjectInfo: async id => {
                if (id !== selected) throw Error("no access");
                return renamed ? {...item(id), friendlyName: "Changed"} : item(id);
            },
        },
        sys_FileManager: {
            getProjectFileByProjectUuid: async (id, name, password, format) => {
                assert.deepEqual([id, name, password, format], [selected, "HardwareCI", undefined, "epro2"]);
                if (deny) throw Error("no permission");
                transfers++;
                if (switchDuringRead) current = selected;
                return content;
            },
            extractProjectInfo: async () => ({title: "Selected"}),
        },
        sys_FileSystem: {saveFileToFileSystem: async (file, f) => {
            assert.equal(file, "generated"); assert.equal(f, content);
            writes++;
            return true;
        }},
    };
    const invoke = args => run(api, {args});
    const {scope, rows} = await invoke({});
    assert.equal(rows.length, 2);
    assert.equal(scope.current, active);
    assert.equal(rows[0].id, active);
    assert.equal((await invoke({scope, team, folder: "unknown"})).error, "changed");
    const folder = await invoke({scope, team, folder: "sub"});
    assert.deepEqual(folder.rows, [rows[1]]);
    assert.ok(folder.partial);
    const getFolder = api.dmt_Folder.getFolderInfo;
    api.dmt_Folder.getFolderInfo = async id => ({...await getFolder(id), teamUuid: "wrong-owner"});
    assert.deepEqual((await invoke({scope, team, folder: "sub"})).rows, []);
    api.dmt_Folder.getFolderInfo = getFolder;
    assert.equal((await invoke({scope, lookup: "f".repeat(32)})).error, "missing");
    const preview = await invoke({scope, lookup: selected});
    assert.equal(preview.rows.length, 1);
    const request = {scope, project: preview.rows[0], inline: 1000, limit: 1024, output: "generated"};
    user = "";
    assert.equal((await invoke(request)).error, "login");
    user = "other";
    assert.equal((await invoke(request)).error, "changed");
    user = "user"; current = selected;
    assert.equal((await invoke(request)).error, "changed");
    current = active; renamed = true;
    assert.equal((await invoke(request)).error, "changed");
    renamed = false; deny = true;
    assert.equal((await invoke(request)).error, "download");
    assert.equal(transfers, 0);
    deny = false;
    const valid = await invoke(request);
    assert.equal(valid.sha256, createHash("sha256").update(await content.text()).digest("hex"));
    assert.equal(Buffer.from(valid.data, "base64").toString(), await content.text());
    assert.equal(writes, 0);
    const file = await invoke({...request, inline: 1});
    assert.equal(file.sha256, valid.sha256);
    assert.equal(file.data, undefined);
    assert.equal(writes, 1);
    assert.equal((await invoke({...request, limit: 1})).error, "size");
    switchDuringRead = true;
    assert.equal((await invoke({...request, inline: 1})).error, "changed");
    assert.equal(writes, 1);
    current = "c".repeat(64);
    api.sys_FileManager.getProjectFile = async (name, password, format) => {
        assert.deepEqual([name, password, format], ["HardwareCI", undefined, "epro2"]);
        return content;
    };
    const local = await invoke({});
    const fromWindow = await invoke({...request, scope: local.scope, project: local.rows[0]});
    assert.equal(fromWindow.method, "getProjectFile");
    assert.equal(fromWindow.project.id, current);
    assert.equal(fromWindow.sha256, valid.sha256);
}

main().catch(error => { console.error(error); process.exitCode = 1; });
