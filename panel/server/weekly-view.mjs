const FIVE_MINUTES = 5 * 60000;

export class WeeklyView {
  constructor({weekly,now=Date.now}) {
    this.weekly=weekly;this.now=now;this.key=null;this.memoKey=null;this.value=null;this.pending=null;
    this.lastRoomsRef=null;this.lastThreshold=undefined;this.lastConfigKey=null;
  }
  _configKey(data,settings) {
    const rooms=data?.rooms;
    const threshold=settings?.co2Threshold;
    if(rooms&&rooms===this.lastRoomsRef&&threshold===this.lastThreshold&&this.lastConfigKey)return this.lastConfigKey;
    const key=JSON.stringify([(rooms||[]).map(room=>[room.id,room.name,room.temperatureEntity,room.humidityEntity,room.co2Entity]),threshold]);
    this.lastRoomsRef=rooms||null;this.lastThreshold=threshold;this.lastConfigKey=key;
    return key;
  }
  _valid(key,currentNow) {
    const updatedAt=Date.parse(this.value?.updatedAt);
    return this.key===key&&Number.isFinite(updatedAt)&&updatedAt<=currentNow+60000&&currentNow-updatedAt<30*60000;
  }
  snapshot(data,settings={}) {
    const currentNow=this.now();
    const key=this._configKey(data,settings);
    const bucket=Math.floor(currentNow/FIVE_MINUTES);
    const latestTs=typeof data?.updatedAt==='string'?data.updatedAt:'';
    const memoKey=`${key}:${bucket}`;
    const fresh=this._valid(key,currentNow);
    if(!this.pending&&(!fresh||this.memoKey!==memoKey)) {
      this.pending=Promise.resolve().then(()=>this.weekly.summarize(data,settings)).then(value=>{
        this.key=key;this.value=value;this.memoKey=memoKey;this.latestTs=latestTs;
      }).catch(()=>{this.key=key;this.value=null;this.memoKey=null;}).finally(()=>{this.pending=null;});
    }
    return this._valid(key,currentNow)?this.value:null;
  }
}
