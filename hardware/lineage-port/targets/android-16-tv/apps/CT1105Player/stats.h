#pragma once
#include <algorithm>
#include <cstdint>
#include <sstream>
#include <string>
#include <vector>

struct Frame {
    int64_t ptsUs=0, wanted=0, imageNs=0, acquired=0, sent=0, latch=0, presented=0, released=0;
};
struct Records {
    static constexpr int limit=4096;
    std::vector<Frame> f=std::vector<Frame>(limit);
    int marks=0, acquired=0, sent=0, completed=0, released=0;
    int noFence=0,badFence=0,releaseFences=0,highWater=0,maxHeld=0,full=0,acquireFences=0;
    int status=0,format=0,dataSpace=0,bufW=0,bufH=0;
    uint64_t flags=0;
    bool emitted=false, isYuv=false;
    std::string error;
    std::string report(){
        int ptsErrors=0,tsErrors=0,stampMatch=0,ptsMatch=0,latches=0,seen=0,badLatch=0,badPresent=0;
        int gaps=0,missingRelease=0;
        int64_t first=0,last=0,previousLatch=0,maxGap=0,maxQueue=0,firstLatch=0;
        for(int i=0;i<std::min(std::max(marks,acquired),limit);++i){
            const auto& r=f[i];
            if(i>0 && i<marks && r.ptsUs<=f[i-1].ptsUs)ptsErrors++;
            if(i>0 && i<acquired && r.imageNs<=f[i-1].imageNs)tsErrors++;
            if(i<marks && i<acquired && r.imageNs==r.wanted)stampMatch++;
            if(i<marks && i<acquired && r.imageNs==r.ptsUs*1000)ptsMatch++;
            if(r.sent>0 && !r.released)missingRelease++;
            if(r.latch>0){
                if(!firstLatch)firstLatch=r.latch;
                if(r.latch<=previousLatch)badLatch++;
                previousLatch=r.latch;
                maxQueue=std::max(maxQueue,r.latch-r.sent);
                latches++;
            }
            if(r.presented>0){
                if(last>0){
                    if(r.presented<=last)badPresent++;
                    maxGap=std::max(maxGap,r.presented-last);
                    if(r.presented-last>25000000)gaps++;
                }
                if(!first)first=r.presented;
                last=r.presented;
                seen++;
            }
        }
        std::ostringstream o;
        o<<"{\"reader\":\""<<(isYuv?"YUV_420_888":"PRIVATE")<<"\",\"error\":\""<<error<<"\"";
        auto value=[&](const char*k,int64_t v){o<<",\""<<k<<"\":"<<v;};
        value("status",status);value("marks",marks);value("acquired",acquired);
        value("submitted",sent);value("completed",completed);value("released",released);
        value("missingReleases",missingRelease);value("ptsOrderErrors",ptsErrors);value("timestampOrderErrors",tsErrors);
        value("matchedTargets",stampMatch);value("matchedPtsNs",ptsMatch);
        value("latches",latches);value("latchOrderErrors",badLatch);value("presentedFences",seen);
        value("presentOrderErrors",badPresent);value("noPresentFence",noFence);value("badPresentFence",badFence);
        value("gapsAbove25ms",gaps);value("maxPresentGapUs",maxGap/1000);value("maxQueueUs",maxQueue/1000);
        value("firstPresentNs",first);value("lastPresentNs",last);value("firstLatchNs",firstLatch);
        value("lastLatchNs",previousLatch);value("releaseFences",releaseFences);value("acquireFences",acquireFences);
        value("maxHeld",maxHeld);value("maxOutstanding",highWater);value("full",full);
        value("format",format);value("dataSpace",dataSpace);value("usage",flags);value("width",bufW);value("height",bufH);
        value("truncated",std::max(marks,acquired)>limit);
        o<<"}";
        return o.str();
    }
};
