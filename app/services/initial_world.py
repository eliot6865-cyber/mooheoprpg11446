"""Seed the canonical public roster and approved fictional world hooks for a new campaign.

Hidden opportunity leads stay private to their recorded NPC knowers. Public rumors
never reveal exact locations. Travel estimates are documented separately.
"""
import secrets
from uuid import uuid4

from app.domain.calendar import format_world_datetime
from app.domain.models import (
    CharacterRecord, EventRecord, GameState, QuestRecord, RewardDefinitionRecord,
    WeaponAffinityRecord,
)
from app.rules.combat import WEAPON_AFFINITY_TYPES, classify_weapon_affinity_roll
from app.domain.npc_models import (
    InformationRecord, OpportunityRecord, TravelRouteRecord, TravelSegmentRecord,
)


NPC_ROSTER = (
    {
        "name": "진무양", "alias": "북두검옹", "faction_id": "murim_alliance",
        "occupation": "무림맹 원로", "location": "중원 북부",
        "reported_realm": "화경", "public_profile": "정파의 원로급 검객. 정면 승부와 검리의 정통성을 중시한다고 알려짐.",
    },
    {
        "name": "소연화", "alias": "낙화선자", "faction_id": None,
        "occupation": "독립 무인", "location": "강남",
        "reported_realm": "절정", "appearance_grade": "수려",
        "public_profile": "유연한 검법과 경공으로 유명하며 특정 문파에 얽매이지 않는 인물.",
    },
    {
        "name": "모용경", "alias": "백의산군", "faction_id": "murong_clan",
        "occupation": "모용세가 중심 인물", "location": "하북",
        "reported_realm": "초절정",
        "public_profile": "가문의 검술·병법·문무를 겸비한 세가의 중심 인물.",
    },
    {
        "name": "독고천", "alias": "혈수도객", "faction_id": None,
        "occupation": "독립 낭인", "location": "사천 일대",
        "reported_realm": "절정",
        "public_profile": "도법과 실전 경험으로 악명이 높다. 성격과 행적에 대한 평가는 엇갈림.",
    },
    {
        "name": "혜명대사", "alias": "금강선승", "faction_id": "shaolin",
        "occupation": "소림 계통 고승", "location": "중원",
        "reported_realm": "화경",
        "public_profile": "불문 무학과 계율을 중시하는 고승.",
    },
    {
        "name": "백리설", "alias": "설영검희", "faction_id": None,
        "occupation": "독립 무인", "location": "북방과 중원 북부",
        "reported_realm": "절정", "appearance_grade": "절색",
        "public_profile": "빠른 검과 추격전으로 알려진 여성 무인.",
    },
    {
        "name": "곽천뢰", "alias": "벽력창왕", "faction_id": None,
        "occupation": "군 출신 무인", "location": "변경",
        "reported_realm": "초절정",
        "public_profile": "창술과 군진 경험으로 유명하며 관부와 무림 양쪽에 인맥이 있음.",
    },
    {
        "name": "천독노인", "alias": "만독수", "faction_id": None,
        "occupation": "은거 독공가", "location": "사천",
        "reported_realm": "초절정으로 소문",
        "public_profile": "독과 의술에 정통하다는 소문. 실제 경지와 행적은 확인되지 않음.",
    },
    {
        "name": "아라한", "alias": "서역의 철승", "faction_id": None,
        "occupation": "서역 호위 무인", "location": "서역 교역로",
        "reported_realm": "절정으로 알려짐",
        "public_profile": "외가공과 호위술로 유명하며 중원 무림과 교류가 제한적.",
    },
    {
        "name": "위청란", "alias": "청란약선", "faction_id": None,
        "occupation": "의방·약방 연계 의술가", "location": "강남",
        "reported_realm": "일류로 알려짐", "appearance_grade": "수려",
        "public_profile": "의술·약학·독 감별로 명성이 높으며 무력보다 의술로 존경받음.",
    },
)

FACTION_ROSTER = {
    "shaolin": {"name": "소림 계통", "type": "문파", "base": "하남 등봉·소실산 일대", "role": "불문 무학·계율·호법"},
    "wudang": {"name": "무당 계통", "type": "문파", "base": "산남동도 무당산 일대", "role": "도가 수련·검·장·심법"},
    "huashan": {"name": "화산 계통", "type": "문파", "base": "경조·관중 동부 화산 일대", "role": "검법·내공 전승"},
    "kunlun": {"name": "곤륜 계통", "type": "문파", "base": "농우 서쪽·서역권", "role": "산악·변경 무학"},
    "qingcheng": {"name": "청성 계통", "type": "문파", "base": "검남 성도 서쪽 청성산 일대", "role": "검법·경공·산악 수련"},
    "beggars_guild": {"name": "개방", "type": "문파", "base": "장안·낙양·양주·성도 등 교통로", "role": "분타·연락망 중심의 유랑민 네트워크"},
    "tang_clan": {"name": "사천 당문", "type": "세가", "base": "검남·사천 분지 성도 동남 방면", "role": "암기·독물·기계 장치·가문 전승"},
    "murong_clan": {"name": "모용세가", "type": "세가", "base": "하북의 유력 도시권", "role": "세가·검술·문무·가문 정치"},
    "murim_alliance": {"name": "무림맹", "type": "연합체", "base": "낙양", "role": "정파 중심 협의체"},
    "hyunmyeong_cult": {"name": "현명교", "type": "비밀 조직", "base": "농우와 서역 교역로 사이 산악 거점", "role": "마교 계통의 독자 교리·정보 조직"},
    "blood_shadow_tower": {"name": "혈영루", "type": "비밀 조직", "base": "장안·낙양·양주 등 대도시 지부망", "role": "암살·추적·정보 거래"},
    "seven_star_merchant": {"name": "칠성상회", "type": "상단", "base": "장안·낙양·양주·항주·광주", "role": "물자·운송·금융·정보 거래"},
    "iron_guard_escort": {"name": "철위표국", "type": "표국", "base": "중원 주요 육상로와 강남 수운로", "role": "호송·경비·운송"},
    "baicao_valley": {"name": "백초곡", "type": "의술 조직", "base": "검남 산악 약초 산지", "role": "의술·약학·약재 연구"},
    "xuanwu_circuit": {"name": "주전충·선무군", "type": "역사 군벌·지방 권력", "base": "변주·하남", "role": "중원 동부 군사·정치 세력"},
    "hedong_circuit": {"name": "이극용·하동", "type": "역사 군벌·지방 권력", "base": "진양·태원", "role": "사타계 군사 기반"},
    "fengxiang_circuit": {"name": "이무정·봉상", "type": "역사 군벌·지방 권력", "base": "봉상", "role": "관중 서쪽 군사 세력"},
    "xichuan_circuit": {"name": "왕건·서천", "type": "역사 군벌·지방 권력", "base": "성도", "role": "검남 지역 권력"},
    "huainan_circuit": {"name": "양행밀·회남", "type": "역사 군벌·지방 권력", "base": "양주", "role": "장강 하류·회남 권력"},
    "lulong_circuit": {"name": "유인공·노룡", "type": "역사 군벌·지방 권력", "base": "유주", "role": "하북 북부 군사 권력"},
    "qian_luo": {"name": "전류·동남 연해", "type": "역사 군벌·지방 권력", "base": "항주", "role": "동남 연해 지방 권력"},
}


# Route edges are estimated for gameplay navigation, not asserted as historical
# measurements. Normal-road travel uses roughly five li per shijin; mountain and
# difficult routes are slower. The assumptions and every edge are documented.
TRAVEL_ROUTE_SEEDS = (
    ("changan-luoyang", "장안", "낙양", "420", 84, "관도"),
    ("luoyang-central", "낙양", "중원", "120", 24, "관도"),
    ("changan-north", "장안", "중원 북부", "500", 100, "관도"),
    ("north-hebei", "중원 북부", "하북", "600", 120, "관도"),
    ("north-frontier", "중원 북부", "변경", "900", 180, "변경로"),
    ("north-western", "중원 북부", "서역 교역로", "1700", 340, "교역로"),
    ("central-jiangnan", "중원", "강남", "900", 180, "관도·수운"),
    ("jiangnan-yangzhou", "강남", "양주", "240", 48, "수운·육로"),
    ("jiangnan-hangzhou", "강남", "항주", "280", 56, "수운·육로"),
    ("central-sichuan", "중원", "사천", "1400", 280, "관도·산악로"),
    ("sichuan-hills", "사천", "사천 일대", "160", 64, "산악로"),
    ("sichuan-chengdu", "사천", "성도", "100", 20, "관도"),
    ("central-shaolin", "중원", "등봉 소실산 일대", "160", 64, "산악로"),
    ("central-wudang", "중원", "무당산 일대", "550", 220, "산악로"),
    ("central-huashan", "중원", "화산 일대", "260", 104, "산악로"),
    ("sichuan-qingcheng", "사천", "성도 서쪽 청성산 일대", "120", 48, "산악로"),
    ("hebei-murong", "하북", "하북 모용세가 근거지", "80", 16, "관도"),
    ("western-changan", "서역 교역로", "장안", "1900", 380, "교역로"),
    ("frontier-hebei", "변경", "하북", "800", 160, "변경로"),
    # Canonical late-Tang transport axes: regional hubs and intermediate waypoints.
    ("changan-huazhou", "장안", "화주", "100", 20, "관도"),
    ("huazhou-tongguan", "화주", "동관", "90", 18, "관도"),
    ("tongguan-luoyang", "동관", "낙양", "230", 46, "관도"),
    ("luoyang-bianzhou", "낙양", "변주", "180", 36, "관도"),
    ("luoyang-zhengzhou", "낙양", "정주", "140", 28, "관도"),
    ("zhengzhou-bianzhou", "정주", "변주", "180", 36, "관도"),
    ("luoyang-taiyuan", "낙양", "태원", "600", 240, "산악로"),
    ("taiyuan-youzhou", "태원", "유주", "700", 140, "변경로"),
    ("youzhou-weizhou", "유주", "위주", "220", 44, "관도"),
    ("weizhou-shuozhou", "위주", "삭주", "300", 60, "변경로"),
    ("taiyuan-hebei", "태원", "하북", "400", 80, "관도"),
    ("hebei-youzhou", "하북", "유주", "300", 60, "변경로"),
    ("changan-fengxiang", "장안", "봉상", "220", 44, "관도"),
    ("fengxiang-qinzhou", "봉상", "진주", "260", 52, "관도"),
    ("qinzhou-lanzhou", "진주", "난주", "350", 70, "관도"),
    ("lanzhou-hexi", "난주", "하서 회랑", "450", 90, "교역로"),
    ("hexi-dunhuang", "하서 회랑", "돈황", "600", 120, "교역로"),
    ("dunhuang-western", "돈황", "서역 교역로", "500", 100, "교역로"),
    ("changan-hanzhong", "장안", "한중", "500", 200, "산악로"),
    ("hanzhong-chengdu", "한중", "성도", "550", 220, "산악로"),
    ("xiangyang-hanzhong", "양양", "한중", "450", 180, "산악로"),
    ("central-xiangyang", "중원", "양양", "420", 84, "관도"),
    ("xiangyang-jiangling", "양양", "강릉", "250", 50, "수운·육로"),
    ("jiangling-jiangnan", "강릉", "강남", "650", 130, "수운"),
    ("chengdu-emei", "성도", "아미산 일대", "180", 72, "산악로"),
    ("yangzhou-suzhou", "양주", "소주", "180", 36, "수운·육로"),
    ("suzhou-hangzhou", "소주", "항주", "120", 24, "수운·육로"),
    ("hangzhou-mingzhou", "항주", "명주", "220", 44, "수운"),
    ("hangzhou-fuzhou", "항주", "복주", "700", 140, "연해로"),
    ("yangzhou-hongzhou", "양주", "홍주", "600", 120, "수운·육로"),
    ("hongzhou-guangzhou", "홍주", "광주", "1200", 240, "육로"),
    ("fuzhou-guangzhou", "복주", "광주", "1000", 200, "연해로"),
    ("jiangnan-hongzhou", "강남", "홍주", "500", 100, "수운·육로"),
    ("guangzhou-lingnan", "광주", "영남", "160", 32, "관도"),
)


QUEST_SEEDS = (
    {
        "key": "yangzhou-cargo", "client": "칠성상회", "location": "양주",
        "grade": "C", "acceptance_mode": "협력", "deadline": 72,
        "objective": "양주 수운로에서 실종된 약재 화물의 마지막 인계 지점과 행방을 확인한다.",
        "conditions": ["수운 경로와 인계 기록을 대조한다", "화물의 실제 소유자를 확인한다"],
        "restrictions": ["확인되지 않은 인물을 범인으로 단정하지 않는다"],
        "risk": "수운로의 도난·허위 인계 기록 가능성",
        "reward_name": "수운 화물 인계 증표", "reward_category": "문서",
        "known_by": ["소연화", "위청란"],
        "summary": "칠성상회가 양주 수운로의 약재 화물 실종 건을 공개 의뢰했다. 인계 기록과 화물의 행방을 조사할 사람을 모집한다.",
    },
    {
        "key": "luoyang-forged-letter", "client": "무림맹", "location": "낙양",
        "grade": "B", "acceptance_mode": "선점", "deadline": 96,
        "objective": "낙양에서 유통되는 위조 서신의 원본·발신 경로·전달자를 확인한다.",
        "conditions": ["서신의 인장과 문체를 대조한다", "유통 경로를 사건 기록으로 남긴다"],
        "restrictions": ["서신 내용만으로 특정 세력의 책임을 확정하지 않는다"],
        "risk": "정보 왜곡과 세력 간 오해가 확대될 가능성",
        "reward_name": "무림맹 조사 협조패", "reward_category": "증표",
        "known_by": ["진무양", "혜명대사"],
        "summary": "무림맹이 낙양의 위조 서신 유통을 조사할 인원을 모집한다. 최초 수락자에게 기존 선점 규칙이 적용된다.",
    },
    {
        "key": "sichuan-herb-vault", "client": "백초곡", "location": "사천",
        "grade": "B", "acceptance_mode": "협력", "deadline": 120,
        "objective": "사천 약재 창고의 봉인 훼손 경위와 누락된 약재의 이동 경로를 확인한다.",
        "conditions": ["봉인 흔적과 장부를 대조한다", "약재의 진위와 상태를 구분한다"],
        "restrictions": ["미감정 약재를 복용하거나 임의 처분하지 않는다"],
        "risk": "독성 약재와 오염된 보관 용기 가능성",
        "reward_name": "약고 봉인 조사 기록", "reward_category": "문서",
        "known_by": ["천독노인", "독고천"],
        "summary": "백초곡이 사천 약재 창고의 봉인 훼손과 약재 누락을 조사할 협력자를 모집한다.",
    },
    {
        "key": "hebei-escort", "client": "철위표국", "location": "하북",
        "grade": "C", "acceptance_mode": "선점", "deadline": 96,
        "objective": "하북 호송대가 예정 경로에서 이탈한 원인과 마지막 확인 위치를 조사한다.",
        "conditions": ["표국의 출발·경유 기록을 확인한다", "목격 정보의 신뢰도를 구분한다"],
        "restrictions": ["호송대의 생사와 물품 소유권을 추정만으로 확정하지 않는다"],
        "risk": "산적·위장 호송·경로 착오 가능성",
        "reward_name": "표국 호송 조사 증표", "reward_category": "증표",
        "known_by": ["모용경"],
        "summary": "철위표국이 하북 호송대의 행방을 조사할 사람을 모집한다. 선점 의뢰로 등록되어 있다.",
    },
    {
        "key": "frontier-ledger", "client": "변경 군진 연락관", "location": "변경",
        "grade": "A", "acceptance_mode": "협력", "deadline": 144,
        "objective": "변경 보급로에서 누락된 군량 장부의 원본과 인계 과정을 확인한다.",
        "conditions": ["보급 수량과 인계 기록을 대조한다", "군진·상단·표국의 역할을 분리해 기록한다"],
        "restrictions": ["군사 기밀을 승인 없이 외부에 공개하지 않는다"],
        "risk": "보급 차질과 군진·상단 사이의 책임 공방",
        "reward_name": "군진 장부 인수 증표", "reward_category": "문서",
        "known_by": ["곽천뢰"],
        "summary": "변경 보급로의 군량 장부 누락 사건이 공개 조사 의뢰로 등록되었다.",
    },
    {
        "key": "western-caravan", "client": "칠성상회", "location": "서역 교역로",
        "grade": "B", "acceptance_mode": "협력", "deadline": 192,
        "objective": "서역 교역로에서 연락이 끊긴 호송대의 마지막 확인 지점과 생존 흔적을 조사한다.",
        "conditions": ["교역로의 실제 경로와 이동 기록을 확인한다", "목격담의 시각을 대조한다"],
        "restrictions": ["행방이 확인되지 않은 인물의 사망을 단정하지 않는다"],
        "risk": "장거리 이동·산악 지형·교역로 약탈 가능성",
        "reward_name": "서역 호송 조사 지도", "reward_category": "지도",
        "known_by": ["아라한"],
        "summary": "칠성상회가 서역 교역로에서 연락이 끊긴 호송대의 행방을 조사할 협력자를 모집한다.",
    },
    {
        "key": "changan-archive", "client": "장안 서고 관리인", "location": "장안",
        "grade": "C", "acceptance_mode": "협력", "deadline": 120,
        "objective": "장안 폐서고에서 사라진 문서의 목록과 봉인 흔적을 대조한다.",
        "conditions": ["현존 문서와 분실 목록을 대조한다", "봉인과 열람 기록을 확인한다"],
        "restrictions": ["내용이 확인되지 않은 문서를 임의로 반출하지 않는다"],
        "risk": "문서 훼손과 위조 목록 가능성",
        "reward_name": "폐서고 열람 증표", "reward_category": "증표",
        "known_by": [],
        "summary": "장안 서고 관리인이 폐서고 문서 분실 건을 공개 의뢰했다. 열람 기록과 봉인 흔적을 조사할 사람을 모집한다.",
    },
    {
        "key": "chengdu-mechanism", "client": "성도 장인 조합", "location": "성도",
        "grade": "D", "acceptance_mode": "협력", "deadline": 168,
        "objective": "성도 서쪽에서 발견된 기계 장치 파편의 제작 흔적과 원래 용도를 조사한다.",
        "conditions": ["파편의 형태와 결합 흔적을 기록한다", "작동 여부를 확인하기 전 분해하지 않는다"],
        "restrictions": ["미확인 장치를 임의로 작동시키지 않는다"],
        "risk": "장치 파손과 오작동 가능성",
        "reward_name": "기계 장치 조사 보고서", "reward_category": "문서",
        "known_by": [],
        "summary": "성도 장인 조합이 오래된 기계 장치 파편의 출처를 조사할 협력자를 모집한다.",
    },
)


OPPORTUNITY_SEEDS = (
    {
        "key": "jiangnan-herb-ledger", "location": "강남", "available": 0, "expires": 72,
        "known_by": ["소연화", "위청란"],
        "public": "강남의 오래된 약재 창고와 관련된 장부가 다시 나타났다는 소문이 돈다. 정확한 보관 장소와 내용은 확인되지 않았다.",
        "private": "강남의 폐쇄된 약재 창고 주변에서 장부와 표본함의 흔적이 확인되었다. 봉인 상태를 먼저 살펴야 한다.",
        "rewards": [("문서", "강남 약재 장부"), ("약재", "희귀 약초 표본")],
    },
    {
        "key": "hebei-sword-fragment", "location": "하북", "available": 12, "expires": 96,
        "known_by": ["모용경"],
        "public": "하북의 옛 무가와 관련된 검보 잔편이 떠돌고 있다는 소문이다. 진위와 전승 계통은 미확인이다.",
        "private": "하북 모용세가 근거지 외곽의 옛 보관처에서 검보 잔편의 흔적이 보고되었다.",
        "rewards": [("비급", "훼손된 검보 잔편")],
    },
    {
        "key": "sichuan-sealed-vial", "location": "사천", "available": 18, "expires": 108,
        "known_by": ["천독노인"],
        "public": "사천의 오래된 약고에 밀봉된 약병이 남아 있다는 소문이다. 효능과 독성은 확인되지 않았다.",
        "private": "사천의 폐쇄된 약고 안쪽에 밀봉 약병이 보관된 흔적이 있다. 개봉 전 감별이 필요하다.",
        "rewards": [("약병", "밀봉된 미감정 약병")],
    },
    {
        "key": "frontier-supply-ledger", "location": "변경", "available": 24, "expires": 120,
        "known_by": ["곽천뢰"],
        "public": "변경 보급로의 오래된 군량 장부 일부가 사라졌다는 소문이다. 장부의 현재 소유자는 확인되지 않았다.",
        "private": "변경의 폐보급 초소에 군량 장부 원본 일부가 남아 있을 가능성이 있다.",
        "rewards": [("문서", "군량 수송 장부 원본")],
    },
    {
        "key": "north-old-scabbard", "location": "중원 북부", "available": 36, "expires": 144,
        "known_by": ["진무양"],
        "public": "중원 북부의 오래된 검객과 관련된 유물이 발견되었다는 소문이다.",
        "private": "중원 북부 절벽길의 오래된 표식 아래 낡은 검집이 숨겨져 있다는 단서가 있다.",
        "rewards": [("장비", "낡은 검집")],
    },
    {
        "key": "western-silk-map", "location": "서역 교역로", "available": 48, "expires": 168,
        "known_by": ["아라한"],
        "public": "서역 교역로의 옛 운송 경로를 표시한 비단 지도가 존재한다는 소문이다.",
        "private": "서역 교역로의 폐역참에서 비단 지도 조각을 찾을 수 있다는 정보가 있다.",
        "rewards": [("지도", "서역 교역 지도 조각")],
    },
    {
        "key": "central-monastery-script", "location": "중원", "available": 60, "expires": 180,
        "known_by": ["혜명대사"],
        "public": "중원 산중의 폐사찰에 오래된 불문 필사본이 남아 있다는 소문이다.",
        "private": "중원 폐사찰의 무너진 경장 안쪽에 경전 잔편이 보관되어 있다는 단서가 있다.",
        "rewards": [("서적", "불문 경전 잔편")],
    },
    {
        "key": "sichuan-toxin-sample", "location": "사천 일대", "available": 72, "expires": 192,
        "known_by": ["독고천"],
        "public": "사천 산길에서 정체를 알 수 없는 독물 표본이 발견되었다는 소문이다.",
        "private": "사천 일대의 오래된 산길에 밀봉 표본함이 숨겨져 있다는 단서가 있다.",
        "rewards": [("약재", "미감정 독물 표본함")],
    },
    {
        "key": "changan-sealed-bamboo", "location": "장안", "available": 0, "expires": None,
        "known_by": ["아라한"],
        "public": "장안 폐서고에 봉인된 죽간이 남아 있다는 소문이다. 내용과 진위는 확인되지 않았다.",
        "private": "서역 교역로를 통해 전해진 단서에 따르면 장안 폐서고의 안쪽 보관함에 봉인 죽간이 있다.",
        "rewards": [("서적", "봉인된 죽간")],
    },
    {
        "key": "luoyang-alliance-seal", "location": "낙양", "available": 24, "expires": 96,
        "known_by": ["진무양"],
        "public": "낙양의 옛 무림 연맹 인장이 사라진 뒤 다시 모습을 드러냈다는 소문이다.",
        "private": "낙양의 오래된 객잔 창고에 연맹 인장이 숨겨져 있다는 단서가 있다.",
        "rewards": [("증표", "무림맹 옛 인장")],
    },
    {
        "key": "yangzhou-water-ledger", "location": "양주", "available": 36, "expires": 120,
        "known_by": ["소연화"],
        "public": "양주 수운로의 오래된 인계 장부가 발견되었다는 소문이다.",
        "private": "양주 나루터의 폐창고에서 수운 인계 장부를 찾을 수 있다는 단서가 있다.",
        "rewards": [("문서", "수운 인계 장부")],
    },
    {
        "key": "chengdu-mechanical-fragment", "location": "성도", "available": 60, "expires": None,
        "known_by": ["독고천"],
        "public": "성도 서쪽에서 오래된 기계 장치 파편이 발견되었다는 소문이다.",
        "private": "사천 산길을 따라 이동하면 성도 서쪽의 폐공방에 장치 파편이 남아 있다는 정보가 있다.",
        "rewards": [("기계 부품", "고대 기계 장치 파편")],
    },
    {
        "key": "hangzhou-ancient-coins", "location": "항주", "available": 48, "expires": 144,
        "known_by": [],
        "public": "항주 인근에서 출처를 알 수 없는 고화폐 보관함이 발견되었다는 소문이다.",
        "private": None,
        "rewards": [("유물", "미감정 고화폐 보관함")],
    },
    {
        "key": "wudang-stone-rubbing", "location": "무당산 일대", "available": 72, "expires": 180,
        "known_by": [],
        "public": "무당산 일대의 오래된 석각에 무학 구결이 남아 있다는 소문이다.",
        "private": None,
        "rewards": [("문서", "무당산 석각 탁본")],
    },
    {
        "key": "huashan-cave-copy", "location": "화산 일대", "available": 84, "expires": None,
        "known_by": [],
        "public": "화산의 깊은 암굴에서 낡은 무학 필사본이 발견되었다는 소문이다.",
        "private": None,
        "rewards": [("서적", "화산 암굴 필사본")],
    },
    {
        "key": "shaolin-stone-casket", "location": "등봉 소실산 일대", "available": 96, "expires": None,
        "known_by": [],
        "public": "등봉 소실산의 옛 석함 안에 무엇인가 보관되어 있다는 소문이다.",
        "private": None,
        "rewards": [("문서", "소실산 석함 속 문서")],
    },
)


def _build_initial_travel_routes() -> list[TravelRouteRecord]:
    routes = []
    for key, origin, destination, distance, duration, mode in TRAVEL_ROUTE_SEEDS:
        for direction, start, end in (
            ("forward", origin, destination),
            ("reverse", destination, origin),
        ):
            route_id = f"initial:{key}:{direction}"
            routes.append(TravelRouteRecord(
                route_id=route_id,
                origin_location_id=start,
                destination_location_id=end,
                segments=[TravelSegmentRecord(
                    origin_location_id=start,
                    destination_location_id=end,
                    distance_li=distance,
                    travel_time_shijin=duration,
                    travel_mode=mode,
                )],
            ))
    return routes


def _seed_world_hooks(npc_ids: dict[str, str], player_id: str):
    rewards = []
    events = []
    information = []
    quests = []
    opportunities = []
    timestamp = format_world_datetime(0)

    def add_reward(category: str, name: str) -> str:
        reward_id = str(uuid4())
        rewards.append(RewardDefinitionRecord(
            reward_definition_id=reward_id,
            category=category,
            name=name,
            quantity=1,
            status="미감정",
            effect=None,
            information_confidence="미검증",
        ))
        return reward_id

    for seed in QUEST_SEEDS:
        quest_id = str(uuid4())
        event_id = str(uuid4())
        reward_id = add_reward(seed["reward_category"], seed["reward_name"])
        related_npcs = [npc_ids[name] for name in seed["known_by"]]
        quest = QuestRecord(
            quest_id=quest_id,
            grade=seed["grade"],
            client=seed["client"],
            objective=seed["objective"],
            conditions=seed["conditions"],
            restrictions=seed["restrictions"],
            rewards={
                "item_reward_definition_ids": [reward_id],
                "distribution": "기여도 기반 공동 지급",
            },
            deadline=seed["deadline"],
            related_entities=related_npcs,
            risk=seed["risk"],
            contribution={
                "investigation": "현장·기록 확인",
                "intelligence": "정보 신뢰도 대조",
            },
            status="모집중",
            result=None,
            acceptance_mode=seed["acceptance_mode"],
        )
        quests.append(quest)
        events.append(EventRecord(
            event_id=event_id,
            occurred_at=timestamp,
            location=seed["location"],
            cause="신규 캠페인 시작 시점에 이미 접수된 의뢰",
            related_entities=[quest_id, *related_npcs],
            event_type="의뢰 게시",
            conditions=seed["conditions"],
            deadline=seed["deadline"],
            result="모집중",
            impact=seed["risk"],
            information_visibility="공개",
            information_confidence="확인",
        ))
        information.append(InformationRecord(
            information_id=str(uuid4()),
            subject_id=quest_id,
            source_event_id=event_id,
            confidence="확인",
            visibility="공개",
            summary=f"{seed['client']} 의뢰: {seed['objective']} (의뢰 ID: {quest_id})",
            known_by=[player_id, *related_npcs],
        ))

    for seed in OPPORTUNITY_SEEDS:
        opportunity_id = str(uuid4())
        event_id = str(uuid4())
        reward_ids = [
            add_reward(category, name)
            for category, name in seed["rewards"]
        ]
        opportunities.append(OpportunityRecord(
            opportunity_id=opportunity_id,
            location_id=seed["location"],
            available_from_shijin=seed["available"],
            expires_at_shijin=seed["expires"],
            precondition_key="opportunity_open",
            reward_definition_ids=reward_ids,
        ))
        events.append(EventRecord(
            event_id=event_id,
            occurred_at=timestamp,
            location=seed["location"],
            cause="신규 캠페인 세계에 사전 배치된 기연",
            related_entities=[opportunity_id, *reward_ids],
            event_type="기연 배치",
            conditions={
                "available_from_shijin": seed["available"],
                "expires_at_shijin": seed["expires"],
                "precondition_key": "opportunity_open",
            },
            deadline=seed["expires"],
            result="미발견",
            information_visibility="비공개",
            information_confidence="미검증",
        ))
        information.append(InformationRecord(
            information_id=str(uuid4()),
            subject_id=opportunity_id,
            source_event_id=event_id,
            confidence="소문",
            visibility="공개",
            summary=seed["public"],
            known_by=[player_id],
        ))
        if seed["private"] and seed["known_by"]:
            information.append(InformationRecord(
                information_id=str(uuid4()),
                subject_id=opportunity_id,
                source_event_id=event_id,
                confidence="추정",
                visibility="비공개",
                summary=seed["private"],
                known_by=[npc_ids[name] for name in seed["known_by"]],
            ))

    return rewards, events, information, quests, opportunities


def initialize_canonical_world(state: GameState) -> GameState:
    """Attach confirmed public starting NPCs/factions without inventing hidden data."""
    if not isinstance(state, GameState):
        raise TypeError("state must be a validated GameState")
    if state.player is None:
        raise ValueError("player character must exist before world initialization")
    if state.npcs or state.factions or state.world_state.get("initial_world_seed"):
        raise ValueError("canonical initial world is already populated")

    npc_ids = {entry["name"]: str(uuid4()) for entry in NPC_ROSTER}
    npcs = []
    public_profiles = {}
    for entry in NPC_ROSTER:
        faction_id = entry["faction_id"]
        npc_weapon_affinities = []
        for weapon_type in WEAPON_AFFINITY_TYPES:
            roll = secrets.randbelow(100) + 1
            npc_weapon_affinities.append(WeaponAffinityRecord(
                weapon_type=weapon_type,
                grade=classify_weapon_affinity_roll(roll).value,
                roll=roll,
            ))
        npc = CharacterRecord(
            character_id=npc_ids[entry["name"]],
            name=entry["name"],
            weapon_affinities=npc_weapon_affinities,
            occupation=entry["occupation"],
            faction=(
                {"faction_id": faction_id, "name": FACTION_ROSTER[faction_id]["name"]}
                if faction_id else None
            ),
            location=entry["location"],
        )
        npcs.append(npc)
        public_profiles[npc.character_id] = {
            "name": entry["name"],
            "alias": entry["alias"],
            "reported_realm": entry["reported_realm"],
            "appearance_grade": entry.get("appearance_grade"),
            "public_profile": entry["public_profile"],
            "source": "docs/canon/QUICK_GUIDE.md §5.1",
        }

    factions = {
        faction_id: {**details, "source": "docs/canon/WORLD_SETTING.md §6"}
        for faction_id, details in FACTION_ROSTER.items()
    }
    factions["xuanwu_circuit"]["source"] = "docs/canon/WORLD_SETTING.md §3"
    factions["hedong_circuit"]["source"] = "docs/canon/WORLD_SETTING.md §3"
    factions["fengxiang_circuit"]["source"] = "docs/canon/WORLD_SETTING.md §3"
    factions["xichuan_circuit"]["source"] = "docs/canon/WORLD_SETTING.md §3"
    factions["huainan_circuit"]["source"] = "docs/canon/WORLD_SETTING.md §3"
    factions["lulong_circuit"]["source"] = "docs/canon/WORLD_SETTING.md §3"
    factions["qian_luo"]["source"] = "docs/canon/WORLD_SETTING.md §3"

    reward_definitions, scenario_events, information, quests, opportunities = _seed_world_hooks(npc_ids, state.player.character_id)
    travel_routes = _build_initial_travel_routes()
    world_state = dict(state.world_state)
    world_state["initial_world_seed"] = {
        "canonical_start": "0900-01-01T23:00:00",
        "npc_count": len(npcs),
        "faction_count": len(factions),
        "quest_count": len(quests),
        "opportunity_count": len(opportunities),
        "reward_definition_count": len(reward_definitions),
        "travel_route_count": len(travel_routes),
        "scenario_seed_version": "1",
        "npc_profiles": "public_reputation_only",
        "quests": "preplaced_open_world_hooks",
        "opportunities": "preplaced_hidden_opportunities_with_public_rumors",
    }
    records_and_codex = dict(state.records_and_codex)
    records_and_codex["public_npc_profiles"] = public_profiles
    return GameState.model_validate(state.model_dump() | {
        "npcs": [npc.model_dump() for npc in npcs],
        "factions": factions,
        "events": [*state.events, *scenario_events],
        "information": [*state.information, *information],
        "quests": quests,
        "opportunities": opportunities,
        "reward_definitions": reward_definitions,
        "travel_routes": travel_routes,
        "world_state": world_state,
        "records_and_codex": records_and_codex,
    })


__all__ = ["FACTION_ROSTER", "NPC_ROSTER", "OPPORTUNITY_SEEDS", "QUEST_SEEDS", "TRAVEL_ROUTE_SEEDS", "initialize_canonical_world"]
