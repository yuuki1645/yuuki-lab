#include <assert.h>
#include <string.h>
#include <set>
#include "ver002/probe.hpp"
#include "ver002_foot_identity.hpp"

using namespace ver002;

struct FakeMaster {
    uint8_t lastId = 0, lastInstruction = 0, lastParams[2] = {};
    unsigned requests = 0;
    bool answer = true;
    FtPacket response{};
    bool transact(uint8_t id, uint8_t instruction, const uint8_t* params,
                  uint8_t size, FtPacket* reply) {
        assert(size == 2);
        ++requests;
        lastId = id;
        lastInstruction = instruction;
        memcpy(lastParams, params, 2);
        *reply = response;
        return answer;
    }
};
struct FakeSlave {
    uint8_t id = 0, error = 0, len = 0, data[4] = {};
    unsigned replies = 0;
    void sendStatus(uint8_t who, uint8_t err, const uint8_t* bytes, uint8_t n) {
        ++replies;
        id = who; error = err; len = n;
        if (n) memcpy(data, bytes, n);
    }
};

int main() {
    const uint8_t ids[] = {11,12,13,14,15,21,22,23,24,25,19,29};
    std::set<unsigned> unique;
    FakeMaster m;
    for (size_t i = 0; i < kNodeCount; ++i) {
        const auto& node = kNodes[i];
        assert(node.id == ids[i] && unique.insert(node.id).second);
        assert(findNode(node.id) == &node);
        m.response.id = node.id;
        m.response.inst = 0;
        if (i < kJointCount) {
            assert(jointId(i) == node.id && node.kind == Kind::Servo && node.channel == i);
            m.response.len = kFtFeedbackBlockLen;
            memset(m.response.data, 0, sizeof(m.response.data));
            m.response.data[0] = 1; // torque
            m.response.data[2] = 0x40; m.response.data[3] = 8; // goal 2112
            m.response.data[16] = 0; m.response.data[17] = 8; // current pos 2048
            m.response.data[22] = 120; // 12V
            m.response.data[23] = 35;
            m.response.data[29] = 100; // 0.65A

        } else {
            assert(footId(i - kJointCount) == node.id && node.kind == Kind::Foot);
            uint8_t identity[kFootIdentityLen];
            footIdentity(node.id, identity);
            m.response.len = sizeof(identity);
            memcpy(m.response.data, identity, sizeof(identity));
        }
        const auto r = probe(m, node);
        assert(r.status == ProbeStatus::Ok);
        assert(m.lastId == node.id && m.lastInstruction == kFtRead);
        if (i < kJointCount) {
            assert(r.rawPosition == 2048 && m.lastParams[0] == kFtRegFeedbackBlock && m.lastParams[1] == kFtFeedbackBlockLen);
            assert(r.voltage_dv == 120 && r.current_raw == 100 && r.goal == 2112 && r.temp_c == 35 && r.torque == 1);
        } else {
            assert(m.lastParams[0] == kFootIdentityReg && m.lastParams[1] == kFootIdentityLen);
        }
    }
    assert(m.requests == 12 && jointId(10) == kInvalidId && footId(2) == kInvalidId);
    for (unsigned id : {0,1,2,3,4,16,17,18,20,26,27,28,254,255}) {
        assert(findNode(id) == nullptr);
        auto invalid = kNodes[0];
        invalid.id = id;
        assert(probe(m, invalid).status == ProbeStatus::InvalidReply);
    }
    assert(m.requests == 12);
    m.answer = false;
    assert(probe(m, kNodes[0]).status == ProbeStatus::Timeout);
    m.answer = true; m.response.id = 12;
    assert(probe(m, kNodes[0]).status == ProbeStatus::InvalidReply);
    m.response.id = 11; m.response.inst = 5;
    assert(probe(m, kNodes[0]).status == ProbeStatus::DeviceError);
    m.response.inst = 0; m.response.len = 1;
    assert(probe(m, kNodes[0]).status == ProbeStatus::InvalidReply);
    m.response.len = kFtFeedbackBlockLen; m.response.data[16] = 0; m.response.data[17] = 16;
    assert(probe(m, kNodes[0]).status == ProbeStatus::InvalidReply);
    m.response.id = 19; m.response.len = 4;
    memset(m.response.data, 0, 4);
    assert(probe(m, kNodes[10]).status == ProbeStatus::InvalidReply);

    for (uint8_t id : {19,29}) {
        FakeSlave slave;
        FtPacket request{};
        request.id = id; request.inst = kFtPing;
        assert(handleFootIdentity(slave, id, request));
        assert(slave.id == id && slave.len == 0 && slave.error == 0);
        request.inst = kFtRead; request.len = 2;
        request.data[0] = kFootIdentityReg; request.data[1] = kFootIdentityLen;
        assert(handleFootIdentity(slave, id, request));
        assert(validFootIdentity(id, slave.data, slave.len));
        request.id = 254;   // broadcast: never respond
        assert(!handleFootIdentity(slave, id, request));
        request.id = id == 19 ? 29 : 19;
        assert(!handleFootIdentity(slave, id, request));
        request.id = id; request.inst = kFtWrite;
        assert(!handleFootIdentity(slave, id, request));
        request.inst = kFtRead; request.data[1] = 2;
        assert(!handleFootIdentity(slave, id, request));
        assert(slave.replies == 2);
    }
    assert(ftBuilderOk());
    return 0;
}
