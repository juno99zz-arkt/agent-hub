/**
 * NoJI 디지털 에셋 갤러리 — 드라이브 감시 (GH 디스패처 프로젝트에 파일 추가)
 *
 * 5분마다 구글 드라이브 '나의 디지털 에셋' 폴더(하위 폴더 포함)를 보고,
 * 갤러리에 아직 없는 파일을 agent-hub 저장소 gallery/inbox/ 에 올린다.
 * 그러면 GitHub 작업 '갤러리 에셋 수집'이 미리보기를 만들어 갤러리에 전시한다.
 *
 * - 힉스필드 생성물(hf_YYYYMMDD_HHMMSS_<uuid>.mp4/png 등)은 이름만 보낸다. 원본은 힉스필드에서 받는다.
 * - 그 밖의 파일·HTML은 25MB 이하면 파일 자체를 올린다. 더 크면 건너뛴다(작업 기록에 남음).
 * - 토큰은 디스패처와 같은 스크립트 속성 GH_TOKEN 을 쓴다.
 *   이 토큰에 agent-hub 저장소 'Contents: Read and write' 권한이 있어야 한다.
 *
 * 처음 한 번: setupGalleryWatch() 실행 → 드라이브 접근 권한 허용.
 */

const GW_FOLDER_ID = '1hVqBwyVEVxuURSP7FqpTaYdo6iajXmFA';   // 나의 디지털 에셋
const GW_REPO = 'juno99zz-arkt/agent-hub';
const GW_MAX_PER_RUN = 5;
const GW_MAX_BYTES = 25 * 1024 * 1024;
const GW_HF = /^hf_\d{8}_\d{6}_[0-9a-f-]{36}\.(mp4|mov|webm|png|jpe?g|webp)$/i;
const GW_TYPES = /\.(mp4|mov|webm|m4v|png|jpe?g|webp|gif|html?)$/i;

function setupGalleryWatch() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'syncGalleryAssets')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('syncGalleryAssets').timeBased().everyMinutes(5).create();
  syncGalleryAssets();
  Logger.log('갤러리 드라이브 감시: 5분 트리거 설정 완료');
}

function syncGalleryAssets() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(1000)) return;
  try {
    const token = PropertiesService.getScriptProperties().getProperty('GH_TOKEN');
    if (!token) throw new Error('스크립트 속성 GH_TOKEN 이 없습니다');

    const known = gwKnownIds_(token);
    const files = [];
    gwCollect_(DriveApp.getFolderById(GW_FOLDER_ID), files);
    const fresh = files.filter(f => !known.has(f.getId()) && GW_TYPES.test(f.getName()));
    if (!fresh.length) return;

    const props = PropertiesService.getScriptProperties();
    const sent = JSON.parse(props.getProperty('GALLERY_SENT') || '[]');
    let n = 0;
    for (const f of fresh) {
      if (n >= GW_MAX_PER_RUN) break;
      const id = f.getId(), name = f.getName(), size = f.getSize();
      const meta = {
        drive_id: id, name: name, mime: f.getMimeType(), size: size,
        created: f.getDateCreated().toISOString(),
      };
      if (!GW_HF.test(name)) {
        if (size > GW_MAX_BYTES) meta.too_big = true;
        else gwPut_(token, `gallery/inbox/${id}.bin`, Utilities.base64Encode(f.getBlob().getBytes()), `갤러리 inbox: ${name}`);
      }
      gwPut_(token, `gallery/inbox/${id}.json`,
        Utilities.base64Encode(JSON.stringify(meta), Utilities.Charset.UTF_8), `갤러리 inbox: ${name}`);
      sent.push(id);
      n++;
    }
    props.setProperty('GALLERY_SENT', JSON.stringify(sent.slice(-300)));
    Logger.log(`갤러리 inbox에 ${n}개 올림 (남은 새 파일 ${fresh.length - n}개는 다음 실행)`);
  } finally {
    lock.releaseLock();
  }
}

// 이미 처리됐거나(inbox 대기 포함) 최근에 보낸 파일 id
function gwKnownIds_(token) {
  const known = new Set(JSON.parse(PropertiesService.getScriptProperties().getProperty('GALLERY_SENT') || '[]'));
  const m = gwGet_(token, 'gallery/manifest.json', 'application/vnd.github.raw+json');
  JSON.parse(m).handled.forEach(id => known.add(id));
  const inbox = JSON.parse(gwGet_(token, 'gallery/inbox', 'application/vnd.github+json'));
  inbox.forEach(e => known.add(String(e.name).replace(/\.(json|bin)$/, '')));
  return known;
}

function gwCollect_(folder, out) {
  const it = folder.getFiles();
  while (it.hasNext()) out.push(it.next());
  const sub = folder.getFolders();
  while (sub.hasNext()) gwCollect_(sub.next(), out);
}

function gwGet_(token, path, accept) {
  const r = UrlFetchApp.fetch(`https://api.github.com/repos/${GW_REPO}/contents/${path}?ref=main`, {
    headers: { Authorization: 'Bearer ' + token, Accept: accept, 'X-GitHub-Api-Version': '2022-11-28' },
    muteHttpExceptions: true,
  });
  if (r.getResponseCode() !== 200) throw new Error(`GitHub 읽기 실패 ${path}: ${r.getResponseCode()} ${r.getContentText().slice(0, 200)}`);
  return r.getContentText();
}

function gwPut_(token, path, b64, message) {
  const r = UrlFetchApp.fetch(`https://api.github.com/repos/${GW_REPO}/contents/${path}`, {
    method: 'put',
    contentType: 'application/json',
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' },
    payload: JSON.stringify({ message: message, content: b64, branch: 'main' }),
    muteHttpExceptions: true,
  });
  const c = r.getResponseCode();
  if (c !== 201 && c !== 200 && c !== 422) {   // 422 = 이미 있음
    throw new Error(`GitHub 올리기 실패 ${path}: ${c} ${r.getContentText().slice(0, 200)}`);
  }
}
