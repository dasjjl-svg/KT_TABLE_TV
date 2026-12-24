import { open, mkdir, chmod, lstat } from 'node:fs/promises';
import { constants } from 'node:fs';
import { join } from 'node:path';
import { writePrivateJson } from './legacy-auth.mjs';

export class HomeAssistant {
  constructor({url, dataDir, clientId, fetchImpl=fetch, WebSocketImpl=WebSocket}) {
    this.url = url.replace(/\/$/, ''); this.dataDir = dataDir; this.clientId = clientId; this.fetch = fetchImpl;
    this.tokens = null; this.refreshing = null; this.WebSocketImpl = WebSocketImpl;
    this.ws = null; this.wsConnecting = null; this.wsAuthenticated = false; this.wsNextId = 1;
    this.wsPending = new Map(); this.wsPingTimer = null; this.wsPongTimer = null; this.wsReconnectTimer = null;
    this.closed = false;
  }
  get connected() { return !!this.tokens?.refresh_token; }
  async init() {
    await mkdir(this.dataDir, {recursive:true,mode:0o700});
    const directory=await lstat(this.dataDir);
    if(!directory.isDirectory()||directory.isSymbolicLink()||directory.uid!==process.getuid())throw new Error('인증정보 저장 폴더를 확인해 주세요.');
    await chmod(this.dataDir,0o700);
    let handle;
    try {
      handle=await open(join(this.dataDir,'auth.json'),constants.O_RDONLY|constants.O_NOFOLLOW);
      const info=await handle.stat();
      if(!info.isFile()||info.uid!==process.getuid()||info.nlink!==1||info.size>65536)throw new Error('인증정보 파일을 확인해 주세요.');
      await handle.chmod(0o600);
      const saved = JSON.parse(await handle.readFile({encoding:'utf8'}));
      if (saved.url === this.url && saved.clientId === this.clientId) this.tokens = saved.tokens;
    } catch(e) { if(e.code !== 'ENOENT' && !(e instanceof SyntaxError)) throw e; }
    finally {await handle?.close();}
  }
  async save() {
    const path = join(this.dataDir,'auth.json');
    await writePrivateJson(path,{url:this.url,clientId:this.clientId,tokens:this.tokens});
  }
  async exchange(code, verifier) {
    const r = await this.fetch(`${this.url}/auth/token`,{method:'POST',redirect:'error',signal:AbortSignal.timeout(10000),
      body:new URLSearchParams({grant_type:'authorization_code',code,client_id:this.clientId,code_verifier:verifier})});
    if(!r.ok) throw new Error('Home Assistant 로그인을 완료하지 못했습니다. 다시 연결해 주세요.');
    const result = await r.json();
    if(!result.refresh_token || !result.access_token) throw new Error('인증 응답에 필요한 정보가 없습니다.');
    this._resetSocket(new Error('인증을 갱신했습니다.'), false);
    this.tokens = {...result,expires_at:Date.now()+result.expires_in*1000}; await this.save();
  }
  async token() {
    if(!this.connected) throw new Error('Home Assistant 연결이 필요합니다.');
    if(this.tokens.access_token && this.tokens.expires_at > Date.now()+60000) return this.tokens.access_token;
    if(!this.refreshing) this.refreshing = (async()=>{
      const r = await this.fetch(`${this.url}/auth/token`,{method:'POST',redirect:'error',signal:AbortSignal.timeout(10000),
        body:new URLSearchParams({grant_type:'refresh_token',refresh_token:this.tokens.refresh_token,client_id:this.clientId})});
      if(!r.ok) { if([400,401,403].includes(r.status)) {this.tokens=null;this._resetSocket(new Error('인증이 해제되었습니다.'), false);await this.save();} throw new Error('인증을 갱신하지 못했습니다. 다시 연결해 주세요.'); }
      const result = await r.json(); this.tokens={...this.tokens,...result,expires_at:Date.now()+result.expires_in*1000}; await this.save(); return this.tokens.access_token;
    })().finally(()=>{this.refreshing=null;});
    return this.refreshing;
  }
  async request(path, options={}) {
    const token = await this.token();
    const r = await this.fetch(`${this.url}${path}`,{...options,redirect:'error',signal:options.signal||AbortSignal.timeout(12000),
      headers:{...options.headers,Authorization:`Bearer ${token}`}});
    if(r.status === 401) {this.tokens.expires_at=0;throw new Error('인증이 만료되었습니다. 잠시 후 다시 시도해 주세요.');}
    if(!r.ok) throw new Error(`Home Assistant 요청 실패 (${r.status}).`);
    return r;
  }
  async json(path,options) { return (await this.request(path,options)).json(); }
  async reachable() {
    try {const r=await this.fetch(`${this.url}/`,{signal:AbortSignal.timeout(4000),redirect:'error'});return r.ok;}catch{return false;}
  }
  close() {
    this.closed = true;
    if (this.wsReconnectTimer) { clearTimeout(this.wsReconnectTimer); this.wsReconnectTimer = null; }
    this._resetSocket(new Error('Home Assistant 연결이 종료되었습니다.'), false);
  }
  _clearTimers() {
    if (this.wsPingTimer) { clearInterval(this.wsPingTimer); this.wsPingTimer = null; }
    if (this.wsPongTimer) { clearTimeout(this.wsPongTimer); this.wsPongTimer = null; }
  }
  _scheduleReconnect() {
    if (this.closed || !this.connected || this.wsReconnectTimer || this.wsConnecting || this.wsAuthenticated) return;
    this.wsReconnectTimer = setTimeout(() => {
      this.wsReconnectTimer = null;
      if (!this.closed && this.connected) this._ensureSocket().catch(() => {});
    }, 2000);
    this.wsReconnectTimer.unref?.();
  }
  _resetSocket(error, allowReconnect = true) {
    this._clearTimers();
    const sock = this.ws;
    const wasAuthed = this.wsAuthenticated;
    this.ws = null;
    this.wsConnecting = null;
    this.wsAuthenticated = false;
    const pending = [...this.wsPending.values()];
    this.wsPending.clear();
    for (const entry of pending) {
      clearTimeout(entry.timer);
      entry.reject(error || new Error('Home Assistant 연결이 종료되었습니다.'));
    }
    if (sock) {
      try { sock.close(); } catch {}
    }
    if (allowReconnect && wasAuthed && !this.closed && this.connected) {
      this._scheduleReconnect();
    }
  }
  _startPing(ws) {
    this._clearTimers();
    this.wsPingTimer = setInterval(() => {
      if (this.ws !== ws || !this.wsAuthenticated) return;
      const id = this.wsNextId++;
      if (this.wsPongTimer) clearTimeout(this.wsPongTimer);
      this.wsPongTimer = setTimeout(() => {
        if (this.ws === ws) this._resetSocket(new Error('Home Assistant 응답 시간이 초과되었습니다.'), true);
      }, 10000);
      this.wsPongTimer.unref?.();
      try {
        ws.send(JSON.stringify({ type: 'ping', id }));
      } catch {
        this._resetSocket(new Error('Home Assistant 연결에 실패했습니다.'), true);
      }
    }, 30000);
    this.wsPingTimer.unref?.();
  }
  async _ensureSocket() {
    if (this.closed) this.closed = false;
    if (this.ws && this.wsAuthenticated) return this.ws;
    if (this.wsConnecting) return this.wsConnecting;
    if (this.wsReconnectTimer) { clearTimeout(this.wsReconnectTimer); this.wsReconnectTimer = null; }
    const promise = (async () => {
      const token = await this.token();
      const url = new URL('/api/websocket', this.url);
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
      return await new Promise((resolve, reject) => {
        let ws;
        try { ws = new this.WebSocketImpl(url); }
        catch { reject(new Error('Home Assistant 연결에 실패했습니다.')); return; }
        this.ws = ws;
        let settled = false;
        const finishAuth = (err) => {
          if (settled) return;
          settled = true;
          clearTimeout(authTimer);
          if (err) {
            if (this.ws === ws) this._resetSocket(err, false);
            else { try { ws.close(); } catch {} }
            reject(err);
          } else {
            this.wsAuthenticated = true;
            this._startPing(ws);
            resolve(ws);
          }
        };
        const authTimer = setTimeout(() => finishAuth(new Error('기기 목록 조회 시간이 초과되었습니다.')), 12000);
        authTimer.unref?.();
        ws.addEventListener('error', () => {
          const err = new Error('Home Assistant 연결에 실패했습니다.');
          if (!settled) finishAuth(err);
          else if (this.ws === ws) this._resetSocket(err, true);
        });
        ws.addEventListener('close', () => {
          const err = new Error('Home Assistant 연결이 종료되었습니다.');
          if (!settled) finishAuth(err);
          else if (this.ws === ws) this._resetSocket(err, true);
        });
        ws.addEventListener('message', event => {
          let message;
          try { message = JSON.parse(event.data); }
          catch {
            const err = new Error('잘못된 서버 응답입니다.');
            if (!settled) finishAuth(err);
            else if (this.ws === ws) this._resetSocket(err, true);
            return;
          }
          if (message.type === 'auth_required') {
            try { ws.send(JSON.stringify({ type: 'auth', access_token: token })); }
            catch { finishAuth(new Error('Home Assistant 연결에 실패했습니다.')); }
          } else if (message.type === 'auth_invalid') {
            const err = new Error('인증을 다시 확인해 주세요.');
            err.code = 'AUTH_EXPIRED';
            finishAuth(err);
          } else if (message.type === 'auth_ok') {
            finishAuth(null);
          } else if (message.type === 'pong') {
            if (this.wsPongTimer) { clearTimeout(this.wsPongTimer); this.wsPongTimer = null; }
          } else if (message.type === 'result') {
            if (this.wsPongTimer) { clearTimeout(this.wsPongTimer); this.wsPongTimer = null; }
            const entry = this.wsPending.get(message.id);
            if (!entry) return;
            this.wsPending.delete(message.id);
            clearTimeout(entry.timer);
            entry.resolve(message);
          }
        });
      });
    })();
    this.wsConnecting = promise;
    try {
      return await promise;
    } finally {
      if (this.wsConnecting === promise) this.wsConnecting = null;
    }
  }
  async websocket(types, retry=true) {
    try {
      const ws = await this._ensureSocket();
      if (!Array.isArray(types) || types.length === 0) return {};
      const results = {};
      await Promise.all(types.map(command => new Promise((resolve, reject) => {
        if (this.ws !== ws || !this.wsAuthenticated) {
          reject(Object.assign(new Error('Home Assistant 연결이 종료되었습니다.'), { code: 'WS_CLOSED' }));
          return;
        }
        const payload = typeof command === 'string' ? { type: command } : command;
        const id = this.wsNextId++;
        const timer = setTimeout(() => {
          this.wsPending.delete(id);
          reject(new Error('기기 목록 조회 시간이 초과되었습니다.'));
        }, 12000);
        timer.unref?.();
        this.wsPending.set(id, {
          type: payload.type,
          timer,
          resolve: message => {
            if (message.success) {
              results[payload.type] = message.result;
              resolve();
            } else if (payload.type === 'get_states') {
              reject(new Error('상태 조회 권한을 확인해 주세요.'));
            } else {
              resolve();
            }
          },
          reject,
        });
        try {
          ws.send(JSON.stringify({ ...payload, id }));
        } catch {
          clearTimeout(timer);
          this.wsPending.delete(id);
          this._resetSocket(new Error('Home Assistant 연결에 실패했습니다.'), true);
          reject(Object.assign(new Error('Home Assistant 연결에 실패했습니다.'), { code: 'WS_CLOSED' }));
        }
      })));
      return results;
    } catch (error) {
      if (error.code === 'AUTH_EXPIRED' && this.tokens) {
        this.tokens.expires_at = 0;
        if (retry) return this.websocket(types, false);
        this.tokens = null;
        await this.save();
      } else if (error.code === 'WS_CLOSED' && retry) {
        return this.websocket(types, false);
      }
      throw error;
    }
  }
}
