# -*- coding: utf-8 -*-
"""
KRX 오픈API 기반 석유·탄소배출권 시세 "과거 2년치 백필(backfill)" 스크립트.

이 파일은 update_krx_commodity.py(매일 최근 7일만 갱신)와 역할이 다르다.
  - 이 파일       : "오늘 ~ 2년 전" 까지의 데이터를 한 번에 몰아서 채워넣는다. 딱 1번만 실행.
  - update_krx_commodity.py : 그 이후로 "매일 최근 며칠치"만 증분 갱신한다 (크론탭으로 반복 실행).

"""

import os
import sys
import json
import time
import requests
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.types import VARCHAR, Date, Float
from sqlalchemy.dialects.mysql import insert as mysqlInsert
from datetime import datetime, timedelta

# ── 1. 파일 위치 기준 경로 잡기 ────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)

ENV_PATH = os.path.join(BASE_DIR, ".env")
SECRET_PATH = os.path.join(BASE_DIR, "secret.json")


# ── 2. .env / secret.json 읽는 함수 (update_krx_commodity.py 와 동일) ──
def loadEnvFile(filePath):
    """.env 파일(KEY=VALUE 형식)을 읽어서 dict 로 반환한다."""
    envVars = {}
    with open(filePath, "r", encoding="utf-8") as f:
        for line in f.readlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                envVars[key.strip()] = value.strip()
    return envVars


def loadSecretFile(filePath):
    """secret.json 파일을 읽어서 dict 로 반환한다."""
    with open(filePath, "r", encoding="utf-8") as f:
        return json.load(f)


def upsertRows(table, conn, keys, dataIter):
    """
    INSERT ... ON DUPLICATE KEY UPDATE 로 동작하게 만드는 함수.
    (중복 없이 안전하게 누적 저장하기 위함)
    """
    pkCols = {"date", "product", "ticker"}
    data = [dict(zip(keys, row)) for row in dataIter]
    if not data:
        return
    stmt = mysqlInsert(table.table).values(data)
    updateDict = {col: stmt.inserted[col] for col in keys if col not in pkCols}
    if updateDict:
        stmt = stmt.on_duplicate_key_update(**updateDict)
    conn.execute(stmt)


def toFloat(value):
    """'-' 또는 빈 값을 0.0으로, 쉼표 포함 숫자 문자열을 float 로 변환."""
    if value is None or value == "" or value == "-":
        return 0.0
    try:
        return float(str(value).replace(",", ""))
    except ValueError:
        return 0.0


def dateRangeList(startDate, endDate):
    """시작일~종료일 사이 모든 날짜를 YYYYMMDD 문자열 리스트로 반환."""
    start = datetime.strptime(startDate, "%Y%m%d")
    end = datetime.strptime(endDate, "%Y%m%d")
    days = (end - start).days
    return [(start + timedelta(days=i)).strftime("%Y%m%d") for i in range(days + 1)]



# STEP 1 - 설정 로드

print(f"[KRX 백필] 실행 시각: {datetime.now():%Y-%m-%d %H:%M:%S}")

envVars = loadEnvFile(ENV_PATH)
dbHost = envVars.get("DB_HOST", "")
dbPort = int(envVars.get("DB_PORT", 3306))
dbUser = envVars.get("DB_USER", "")
dbPass = envVars.get("DB_PASS", "")
dbName = envVars.get("DB_NAME", "")

try:
    secretVars = loadSecretFile(SECRET_PATH)
except Exception as e:
    print(f"secret.json 로드 실패: {e}")
    sys.exit(1)

KRX_AUTH_KEY = secretVars.get("KRX_AUTH_KEY", "")
if not KRX_AUTH_KEY:
    print("secret.json 에 KRX_AUTH_KEY 가 없습니다. 발급받은 인증키를 넣어주세요.")
    sys.exit(1)


# STEP 2 - DB 연결 테스트

engineUrl = f"mysql+pymysql://{dbUser}:{dbPass}@{dbHost}:{dbPort}/{dbName}?charset=utf8mb4"
dbEngine = create_engine(engineUrl)
try:
    with dbEngine.connect() as testConn:
        testConn.execute(text("SELECT 1"))
    print(f"DB 연결 성공: {dbHost}:{dbPort}/{dbName}")
except Exception as e:
    print(f"DB 연결 실패: {e}")
    sys.exit(1)



# STEP 3 - KRX 오픈API 호출 함수 (명세서 기준 정확한 URL)

KRX_OIL_URL = "https://data-dbg.krx.co.kr/svc/apis/gen/oil_bydd_trd"
KRX_ETS_URL = "https://data-dbg.krx.co.kr/svc/apis/gen/ets_bydd_trd"
MAX_RETRY = 5
CALL_SLEEP = 0.3
# CALL_SLEEP : 매 호출 사이에 쉬는 시간(초).
#              update_krx_commodity.py(0.2초)보다 살짝 더 길게 잡은 이유:
#              백필은 호출 횟수가 훨씬 많아서(700번 이상) 서버에 부담을 덜 주기 위함.


def callKrxApi(url, basDd, maxRetry=MAX_RETRY):
    """KRX 오픈API를 하루치(basDd) 호출. 실패 시 재시도/ 끝까지 실패하면 빈 리스트 반환."""
    headers = {"AUTH_KEY": KRX_AUTH_KEY}
    params = {"basDd": basDd}
    lastErr = None
    for attempt in range(maxRetry):
        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            return data.get("OutBlock_1", [])
        except requests.exceptions.HTTPError as e:
            print(f"  [{basDd}] HTTP 오류: {e}")
            return []
        except Exception as e:
            lastErr = e
            wait = 2 * (attempt + 1)
            print(f"  [retry {attempt+1}/{maxRetry}] {basDd} 오류: {e} → {wait}s 대기")
            time.sleep(wait)
    print(f"  [{basDd}] 최대 재시도 초과: {lastErr}")
    return []



# STEP 4 - 백필 대상 날짜 범위: "오늘 ~ 정확히 2년 전" 까지

now = datetime.now()
endDate = now.strftime("%Y%m%d")
startDate = now.replace(year=now.year - 2).strftime("%Y%m%d")
# now.replace(year=now.year - 2) : 오늘 날짜에서 "연도만" 2를 빼서 "정확히 2년 전 오늘"을 구한다.


targetDates = dateRangeList(startDate, endDate)
totalDays = len(targetDates)
print(f"백필 범위: {startDate} ~ {endDate} (총 {totalDays}일, 휴장일 포함)")
print(f"예상 소요시간: 약 {round(totalDays * CALL_SLEEP * 2 / 60, 1)}분 (API 응답시간 별도)")
# totalDays * CALL_SLEEP * 2 : 석유 호출 + 배출권 호출 두 번씩 도니까 대략적인 최소 대기시간 추정.
# 실제로는 API 응답시간이 추가로 더 걸리니 "최소 예상치"일 뿐이다.



# STEP 5 - 석유시장 backfill (날짜를 하나씩 돌면서 호출 → 모아서 한 번에 저장)

oilDtypes = {"date": Date(), "product": VARCHAR(40),
             "close": Float(), "volume": Float(), "amount": Float()}

oilRows = []
oilSuccessDays = 0
oilEmptyDays = 0

print("\n[석유시장] 백필 시작...")
for idx, basDd in enumerate(targetDates, 1):
    # enumerate(targetDates, 1) : 리스트를 돌면서 "1번째, 2번째, ..." 처럼
    #                              순번(idx)도 같이 가져오는 함수. 진행률 출력에 사용.

    rows = callKrxApi(KRX_OIL_URL, basDd)

    if rows:
        oilSuccessDays += 1
        for r in rows:
            oilRows.append({
                "date": datetime.strptime(r["BAS_DD"], "%Y%m%d").date(),
                "product": r["OIL_NM"],
                "close": toFloat(r.get("WT_AVG_PRC")),
                "volume": toFloat(r.get("ACC_TRDVOL")),
                "amount": toFloat(r.get("ACC_TRDVAL")),
            })
    else:
        oilEmptyDays += 1
        # 휴장일(주말/공휴일)은 데이터가 비어서 오는 게 정상이라 에러로 취급하지 않는다.

    if idx % 50 == 0 or idx == totalDays:
        # 50일마다 그리고 마지막에 진행 상황을 출력 (전체 로그가 너무 길어지지 않게).
        print(f"  진행: [{idx}/{totalDays}] {basDd} | 데이터 있는 날: {oilSuccessDays}일")

    time.sleep(CALL_SLEEP)

print(f"[석유시장] 수집 완료 | 데이터 있는 날: {oilSuccessDays}일 / 휴장(빈 응답): {oilEmptyDays}일")

oilSavedCount = 0
if oilRows:
    dfOil = pd.DataFrame(oilRows)
    dfOil.drop_duplicates(subset=["date", "product"], keep="last", inplace=True)
    # 한 번에 700일치를 DB에 넣으면 메모리 부담이 있을 수 있어
    # to_sql 의 chunksize 로 나눠서 보내도록 지정 (한 번에 5000행씩).
    dfOil.to_sql("krx_oil_price", con=dbEngine, if_exists="append",
                 index=False, dtype=oilDtypes, chunksize=5000, method=upsertRows)
    oilSavedCount = len(dfOil)
    print(f"[석유시장] DB 저장 완료: {oilSavedCount:,}건")
else:
    print("[석유시장] 저장할 데이터 없음")


# STEP 6 - 배출권시장 backfill (석유와 동일한 구조)

emiDtypes = {"date": Date(), "ticker": VARCHAR(20),
             "open": Float(), "high": Float(), "low": Float(),
             "close": Float(), "volume": Float()}

emiRows = []
emiSuccessDays = 0
emiEmptyDays = 0

print("\n[배출권시장] 백필 시작...")
for idx, basDd in enumerate(targetDates, 1):
    rows = callKrxApi(KRX_ETS_URL, basDd)

    if rows:
        emiSuccessDays += 1
        for r in rows:
            emiRows.append({
                "date": datetime.strptime(r["BAS_DD"], "%Y%m%d").date(),
                "ticker": r["ISU_NM"],
                "open": toFloat(r.get("TDD_OPNPRC")),
                "high": toFloat(r.get("TDD_HGPRC")),
                "low": toFloat(r.get("TDD_LWPRC")),
                "close": toFloat(r.get("TDD_CLSPRC")),
                "volume": toFloat(r.get("ACC_TRDVOL")),
            })
    else:
        emiEmptyDays += 1

    if idx % 50 == 0 or idx == totalDays:
        print(f"  진행: [{idx}/{totalDays}] {basDd} | 데이터 있는 날: {emiSuccessDays}일")

    time.sleep(CALL_SLEEP)

print(f"[배출권시장] 수집 완료 | 데이터 있는 날: {emiSuccessDays}일 / 휴장(빈 응답): {emiEmptyDays}일")

emiSavedCount = 0
if emiRows:
    dfEmi = pd.DataFrame(emiRows)
    dfEmi.drop_duplicates(subset=["date", "ticker"], keep="last", inplace=True)
    dfEmi.to_sql("krx_emission_price", con=dbEngine, if_exists="append",
                 index=False, dtype=emiDtypes, chunksize=5000, method=upsertRows)
    emiSavedCount = len(dfEmi)
    print(f"[배출권시장] DB 저장 완료: {emiSavedCount:,}건")
else:
    print("[배출권시장] 저장할 데이터 없음")



# STEP 7 - 완료 요약

dbEngine.dispose()
completedAt = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
print("=" * 50)
print(f"[KRX 백필] 완료: {completedAt}")
print(f"  석유   : {oilSavedCount:,}건 저장 (영업일 {oilSuccessDays}일)")
print(f"  배출권 : {emiSavedCount:,}건 저장 (영업일 {emiSuccessDays}일)")
print("=" * 50)
print("\n이후부터는 update_krx_commodity.py 를 크론탭에 등록해서")
print("매일 최근 며칠치만 증분 갱신하면 된다.")
