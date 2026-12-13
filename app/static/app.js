
  let savePanelRequest = 0;

  async function renderSavePanel() {
    const requestId = ++savePanelRequest;
    playerDataDescription.textContent = "이 기기의 브라우저 저장본을 관리합니다. 파일로 내보내거나 다른 기기에서 가져올 수 있습니다. 무결성 확인과 외부 검증은 구분됩니다.";
    playerDataContent.replaceChildren();
    const status = document.createElement("p");
    status.textContent = "현재 저장 상태: 자동 저장 사용 · 외부 검증 상태: 미검증";
    const exportButton = document.createElement("button");
    exportButton.type = "button"; exportButton.className = "preview-submit"; exportButton.textContent = "세이브 파일 내보내기";
    exportButton.addEventListener("click", async () => {
      exportButton.disabled = true; status.textContent = "세이브 파일을 구성하고 있습니다...";
      try {
        const contents = await window.localGameEngine.exportSave();
        const blob = new Blob([contents], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a"); anchor.href = url; anchor.download = "wuxia-rpg-save.json";
        document.body.append(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
        status.textContent = "세이브 파일을 내보냈습니다. 파일의 검증 상태는 미검증이며, 체크섬은 손상 여부 확인용입니다.";
      } catch (error) { status.textContent = "내보내기 실패: " + error.message; }
      finally { exportButton.disabled = false; }
    });
    const importInput = document.createElement("input"); importInput.type = "file"; importInput.accept = "application/json,.json"; importInput.hidden = true;
    const importButton = document.createElement("button"); importButton.type = "button"; importButton.className = "preview-submit"; importButton.textContent = "세이브 파일 가져오기";
    importButton.addEventListener("click", () => importInput.click());
    importInput.addEventListener("change", async () => {
      const file = importInput.files && importInput.files[0]; if (!file) return;
      importButton.disabled = true; status.textContent = "세이브 파일의 형식·체크섬·정본 버전을 확인하고 있습니다...";
      try {
        const snapshot = await window.localGameEngine.importSave(await file.text());
        resetGmAiSession();
        playerReadModel = snapshot.player;
        playerGameEnded = false;
        window.setGameMenuVisible?.(true);
        status.textContent = "세이브 파일을 가져와 이 기기에 저장했습니다. 외부 검증 상태는 미검증입니다.";
        renderPlayerPanel(0);
      } catch (error) {
        if (error.archiveKey) {
          status.textContent = "정본 버전이 다른 세이브는 복원하지 않았습니다. 원본은 보관했으며 아래에서 내보낼 수 있습니다.";
          await refreshArchiveOptions();
        } else {
          status.textContent = "가져오기 실패: " + error.message;
        }
      } finally { importButton.disabled = false; importInput.value = ""; }
    });
    const archiveSection = document.createElement("div");
    archiveSection.className = "preview-card";
    const archiveHeading = document.createElement("h4");
    archiveHeading.textContent = "보관된 세이브 원본";
    const archiveDescription = document.createElement("p");
    archiveDescription.textContent = "정본 버전 차이 등으로 복원하지 않은 저장본을 원본 그대로 내보냅니다. 내보낸 파일은 현재 정본에 자동 적용되지 않습니다.";
    const archiveSelect = document.createElement("select");
    archiveSelect.setAttribute("aria-label", "보관된 세이브 원본 선택");
    const archiveExportButton = document.createElement("button");
    archiveExportButton.type = "button";
    archiveExportButton.className = "preview-submit";
    archiveExportButton.textContent = "보관본 원본 내보내기";
    const archiveStatus = document.createElement("p");
    archiveStatus.className = "pending-footnote";
    async function refreshArchiveOptions() {
      archiveSelect.replaceChildren();
      const archives = await window.localGameEngine.saveStore.listArchives();
      if (!archives.length) {
        const option = document.createElement("option");
        option.value = "";
        option.textContent = "보관된 세이브가 없습니다.";
        archiveSelect.append(option);
        archiveSelect.disabled = true;
        archiveExportButton.disabled = true;
        archiveStatus.textContent = "이 기기에 보관된 원본이 없습니다.";
        return;
      }
      archiveSelect.disabled = false;
      archiveExportButton.disabled = false;
      for (const archive of archives) {
        const option = document.createElement("option");
        option.value = archive.key;
        const archivedAt = archive.archived_at ? new Date(archive.archived_at).toLocaleString("ko-KR") : "날짜 정보 없음";
        option.textContent = archivedAt + " · " + archive.size.toLocaleString("ko-KR") + "자";
        archiveSelect.append(option);
      }
      archiveStatus.textContent = archives.length + "개의 원본 보관본이 있습니다. 원본은 수정하지 않습니다.";
    }
    archiveExportButton.addEventListener("click", async () => {
      const key = archiveSelect.value;
      if (!key) return;
      archiveExportButton.disabled = true;
      try {
        const contents = await window.localGameEngine.saveStore.readArchive(key);
        if (typeof contents !== "string" || !contents) throw new Error("선택한 보관본을 찾을 수 없습니다.");
        const archive = (await window.localGameEngine.saveStore.listArchives()).find(item => item.key === key);
        const stamp = (archive?.archived_at || "backup").replace(/[:.]/g, "-");
        const blob = new Blob([contents], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = "wuxia-rpg-archived-save-" + stamp + ".json";
        document.body.append(anchor); anchor.click(); anchor.remove(); URL.revokeObjectURL(url);
        archiveStatus.textContent = "보관된 세이브 원본을 그대로 내보냈습니다. 현재 정본과 호환되는지는 별도 검토가 필요합니다.";
      } catch (error) {
        archiveStatus.textContent = "보관본 내보내기 실패: " + error.message;
      } finally { archiveExportButton.disabled = false; }
    });
    try { await refreshArchiveOptions(); }
    catch (error) { archiveStatus.textContent = "보관 목록을 불러오지 못했습니다: " + error.message; }
    archiveSection.append(archiveHeading, archiveDescription, archiveSelect, archiveExportButton, archiveStatus);
    if (requestId !== savePanelRequest || currentPanelIndex !== 16) return;
    playerDataContent.append(status, exportButton, importButton, importInput, archiveSection);
  }
  function renderHelpPanel() {
    const shortcuts = [
      ["전투 기록", 11],
      ["전투 준비·전술", 22],
      ["상세 능력치", 1],
      ["수련·성장", 17],
      ["무공", 3],
      ["무공 도감", 7],