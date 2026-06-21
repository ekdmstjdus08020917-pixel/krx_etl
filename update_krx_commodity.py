# -*- coding: utf-8 -*-
"""
KRX 오픈API 기반 석유·탄소배출권 시세 "일별 증분 적재" 스크립트.

db_create_krx.py 가 만들어둔 비어있는 장부에
매일 그날그날의 시세를 적어넣는 일을 하는 스크립트.

데이터 출처 (명세서 기준, KRX 오픈API):
  - 석유시장 일별매매정보  : https://data-dbg.krx.co.kr/svc/apis/gen/oil_bydd_trd
  - 배출권시장 일별매매정보 : https://data-dbg.krx.co.kr/svc/apis/gen/ets_bydd_trd
  - 요청 시 AUTH_KEY 헤더에 발급받은 인증키를 넣어야 한다.
  - 요청 파라미터는 {"basDd": "YYYYMMDD"} 단 하나뿐 (하루치씩만 조회 가능).
"""

import os
# os : 파일 경로 다루는 모듈. .env, secret.json 의 위치를 찾는 데 쓴다.
import sys
# sys : 에러 시 프로그램을 깔끔히 종료(sys.exit)시키는 데 쓴다.
import json
# json : secret.json 파일(JSON 형식)을 파이썬 딕셔너리로 읽어오는 데 쓴다.
import time
# time : API를 너무 빠르게 연속 호출하지 않도록 잠깐 쉬는 데(time.sleep) 쓴다.
import requests
# requests : 파이썬에서 웹/API에 HTTP 요청을 보내는 가장 널리 쓰이는 라이브러리.
#            KRX 오픈API 서버에 GET 요청을 보내는 데 쓴다.
import pandas as pd
# pandas : 표 형태(행/열) 데이터를 다루는 라이브러리. 엑셀과 비슷한 역할.
#          API에서 받은 데이터를 정리해서 DB에 넣기 좋은 표 형태로 만든다.
from sqlalchemy import create_engine, text
# create_engine : DB 접속 통로를 만드는 함수 (db_create_krx.py 와 동일)
# text          : 순수 SQL 문자열을 sqlalchemy 가 실행 가능한 형태로 감싸는 함수
from sqlalchemy.types import VARCHAR, Date, Float
# 이 세 가지는 "pandas의 DataFrame을 DB 테이블에 저장할 때
# 각 컬럼을 어떤 SQL 타입으로 만들지" 지정하는 데 쓰는 타입 클래스들.
from sqlalchemy.dialects.mysql import insert as mysqlInsert
# mysqlInsert : MySQL 전용 INSERT 문법(ON DUPLICATE KEY UPDATE)을
#               sqlalchemy 코드로 만들 수 있게 해주는 함수.
#               "이미 있으면 덮어쓰기" UPSERT 의 핵심 도구.
from datetime import datetime, timedelta
# datetime : 오늘 날짜, 특정 날짜를 다루는 클래스.
# timedelta : "며칠 전"과 "며칠 후" 처럼 날짜끼리 더하고 빼는 데 쓰는 클래스.

# ── 1. 이 파일이 있는 폴더를 기준으로 경로 잡기  ─────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)
sys.path.insert(0, BASE_DIR)

ENV_PATH = os.path.join(BASE_DIR, ".env")
SECRET_PATH = os.path.join(BASE_DIR, "secret.json")
# ENV_PATH, SECRET_PATH : .env 와 secret.json 의 전체 경로를 미리 변수로 만들어둔다.



# ── 2. .env 파일을 직접 읽는 함수 ─────────────────────────────────
def loadEnvFile(filePath):
    """
    .env 파일(KEY=VALUE 형식, 한 줄에 하나씩)을 읽어서 dict 로 반환한다.
    예) DB_HOST=127.0.0.1  →  {"DB_HOST": "127.0.0.1"}
    """
    envVars = {}
    # envVars : 결과를 담을 빈 딕셔너리. 이 안에 KEY: VALUE로 채워나간다.

    with open(filePath, "r", encoding="utf-8") as f:
        # open(파일경로, "r", encoding="utf-8") : 파일을 읽기 모드로 연다.
        # with ... as f : 이 블록이 끝나면 파일을 자동으로 닫아준다.

        for line in f.readlines():
            # f.readlines() : 파일의 모든 줄을 리스트로 가져온다.
            # for line in ... : 한 줄씩 반복하며 처리.

            line = line.strip()
            # .strip() : 줄 앞뒤의 공백과 줄바꿈 문자(\n) 등을 제거.

            if line and not line.startswith("#") and "=" in line:
                # line              → 빈 줄이 아닌지 확인 (빈 문자열은 False로 취급됨)
                # not line.startswith("#") → '#'으로 시작하는 주석 줄은 건너뛰기
                # "=" in line       → KEY=VALUE 형식인지(등호가 있는지) 확인

                key, value = line.split("=", 1)
                # line.split("=", 1) : 문자열을 "=" 기준으로 딱 1번만 나눈다.
                # 1을 준 이유: 비밀번호 안에 "=" 문자가 들어있어도
                #              맨 처음 "=" 만 기준으로 나누고 나머지는 값으로 취급하기 위해서라고함.

                envVars[key.strip()] = value.strip()
                # 키와 값 양쪽의 공백을 한 번 더 제거하고 딕셔너리에 저장.

    return envVars
    # 다 채운 딕셔너리를 함수 호출한 쪽으로 돌려줌.


# ── 3. secret.json 파일을 읽는 함수 ───────────────────────────────
def loadSecretFile(filePath):
    """secret.json 파일을 읽어서 dict 로 반환한다."""
    with open(filePath, "r", encoding="utf-8") as f:
        return json.load(f)
        # json.load(f) : 파일 안의 JSON 텍스트를 파이썬 딕셔너리로 변환해서 반환.
        #                예) {"KRX_AUTH_KEY": "abc123"} → {"KRX_AUTH_KEY": "abc123"}


# ── 4. DB에 "있으면 갱신, 없으면 추가"(UPSERT) 하도록 도와주는 함수 ──────
def upsertRows(table, conn, keys, dataIter):
    """
    pandas의 to_sql(method=...) 에 넘겨줄 함수.
    원래 to_sql 은 기본적으로 "단순 INSERT"만 하는데
    이 함수를 끼워주면 "이미 있는 행은 업데이트, 없으면 새로 추가"로 동작이 바뀐다.
    
    table    : 어떤 테이블에 넣을지 
    conn     : DB 연결 객체 
    keys     : 컬럼 이름 목록 
    dataIter : 실제 데이터 행들 
    """
    pkCols = {"date", "product", "ticker"}
    # pkCols : "기본키(PRIMARY KEY) 역할을 하는 컬럼들의 집합".
    #          이 컬럼들은 "갱신 대상"이 아니라 "행을 구분하는 기준"이라서
    #          나중에 UPDATE 할 때는 빼고 처리해야 한다.

    data = [dict(zip(keys, row)) for row in dataIter]
    # zip(keys, row) : 컬럼명 리스트와 값 리스트를 한 쌍씩 묶어준다.
    # dict(...)      : 묶인 쌍들을 {컬럼명: 값} 형태의 딕셔너리로 변환.
    # [... for row in dataIter] : 모든 행에 대해 이 변환을 반복 → 딕셔너리 리스트 완성.
    # ex)keys=["date","product","close"], row=(20260620, "휘발유", 1500)
    #     → {"date": 20260620, "product": "휘발유", "close": 1500}

    if not data:
        return
        # 가져올 데이터가 하나도 없으면(빈 리스트) 아무것도 안 하고 함수 종료.

    stmt = mysqlInsert(table.table).values(data)
    # mysqlInsert(테이블).values(데이터) : "이 테이블에 이 데이터들을 INSERT 하겠다"는
    #                                       SQL 문(아직 실행은 안 됨, 준비만)을 만든다.

    updateDict = {col: stmt.inserted[col] for col in keys if col not in pkCols}
    # 기본키가 아닌 컬럼들만 골라서 중복 시 이 값으로 갱신해라는 매핑을 만든다.
    # stmt.inserted[col] : 지금 새로 넣으려는 값을 가리키는 특수 표현.
    # ex) {"close": 새값, "volume": 새값, "amount": 새값}  (date, product는 빠짐)

    if updateDict:
        stmt = stmt.on_duplicate_key_update(**updateDict)
        # PRIMARY KEY가 똑같은 행이 이미 있으면 여기 적힌 컬럼들만 새 값으로 덮어써라.
        # 날짜+제품이 겹치면 새로 추가하는 대신 값만 최신으로 갱신된다.

    conn.execute(stmt)
    # 마지막으로 완성된 SQL 문을 실제로 실행한다.



# STEP 1 - 설정 로드 (.env, secret.json 읽기)

print(f"[KRX 오픈API 석유/배출권] 실행 시각: {datetime.now():%Y-%m-%d %H:%M:%S}")
# datetime.now() : 지금 이 순간의 날짜+시간을 가져온다.
# :%Y-%m-%d %H:%M:%S : f-string 안에서 날짜 형식을 지정하는 문법.
#                       예) 2026-06-21 18:00:05 형태로 출력됨.

envVars = loadEnvFile(ENV_PATH)
# 위에서 만든 함수로 .env 파일을 읽어서 딕셔너리로 받아온다.

dbHost = envVars.get("DB_HOST", "")
dbPort = int(envVars.get("DB_PORT", 3306))
dbUser = envVars.get("DB_USER", "")
dbPass = envVars.get("DB_PASS", "")
dbName = envVars.get("DB_NAME", "")
# dict.get("키", "기본값") : 딕셔너리에서 값을 꺼낸다. 키가 없어도 에러 없이 기본값 반환.
# (os.getenv 와 똑같은 역할이지만 여기선 환경변수가 아니라 우리가 만든 dict에서 꺼낸다)

try:
    secretVars = loadSecretFile(SECRET_PATH)
    # secret.json 을 읽어온다.
except Exception as e:
    print(f"secret.json 로드 실패: {e}")
    sys.exit(1)
    # sys.exit(1) : 프로그램을 즉시 종료시킨다.
    #               괄호 안 숫자(1)는 "비정상 종료"를 의미하는 관례적인 코드.
    #               (0이면 "정상 종료"라는 뜻)
    # secret.json 이 없으면 인증키를 알 수 없으니 더 진행할 이유가 없어서 바로 종료.

KRX_AUTH_KEY = secretVars.get("KRX_AUTH_KEY", "")
# KRX 오픈API 호출에 꼭 필요한 인증키! secret.json 에서 꺼내온다.


if not KRX_AUTH_KEY:
    # not KRX_AUTH_KEY : KRX_AUTH_KEY 가 빈 문자열("")이면 True가 되어 이 블록 실행.
    print("secret.json 에 KRX_AUTH_KEY 가 없습니다. 발급받은 인증키를 넣어주세요.")
    sys.exit(1)
    # 인증키 없이는 API를 호출할 수 없으니 여기서 미리 막아서
    # 나중에 알 수 없는 에러가 나는 것보다 명확한 안내를 주고 끝낸다.



# STEP 2 - DB 연결 테스트

engineUrl = f"mysql+pymysql://{dbUser}:{dbPass}@{dbHost}:{dbPort}/{dbName}?charset=utf8mb4"
dbEngine = create_engine(engineUrl)
# db_create_krx.py 와 똑같은 방식으로 DB 접속 통로를 만든다.

try:
    with dbEngine.connect() as testConn:
        testConn.execute(text("SELECT 1"))
        # SELECT 1 : "그냥 연결이 살아있는지"만 확인하는 가장 단순한 테스트 SQL.
        #            결과 값 자체는 안 쓰고 에러 없이 실행되는지만 확인.
    print(f"DB 연결 성공: {dbHost}:{dbPort}/{dbName}")
except Exception as e:
    print(f"DB 연결 실패: {e}")
    sys.exit(1)
    # DB 연결이 안 되면 데이터를 저장할 곳이 없으니 더 진행할 필요가 없어서 종료.


# STEP 3 - KRX 오픈API 호출 함수들 (명세서에 적힌 정확한 URL 사용)

KRX_OIL_URL = "https://data-dbg.krx.co.kr/svc/apis/gen/oil_bydd_trd"
KRX_ETS_URL = "https://data-dbg.krx.co.kr/svc/apis/gen/ets_bydd_trd"
# 명세서(Spec.docx, Spec (1).docx)에 적혀있던 두 API의 주소.
MAX_RETRY = 7
# 네트워크 오류 등으로 실패했을 때 최대 몇 번까지 다시 시도할지 정하는 값.


def callKrxApi(url, basDd, maxRetry=MAX_RETRY):
    """
    KRX 오픈API를 한 번 호출하는 함수.
    url    : KRX_OIL_URL 또는 KRX_ETS_URL
    basDd  : 조회하고 싶은 날짜 (YYYYMMDD 문자열, 예: "20260620")
    반환값 : 그날의 데이터 리스트(OutBlock_1). 실패하거나 데이터 없으면 빈 리스트.
    """
    headers = {"AUTH_KEY": KRX_AUTH_KEY}
    # headers : HTTP 요청에 같이 보내는 "부가 정보".
    #           KRX 오픈API는 인증키를 "AUTH_KEY"라는 이름의 헤더에 담아 보내야 한다.

    params = {"basDd": basDd}
    # params : URL 뒤에 붙는 쿼리 파라미터.
    #          명세서의 InBlock_1 에 적힌 그대로 "basDd" 하나만 보내면 된다.

    lastErr = None
    # lastErr : 재시도하다가 마지막으로 발생한 에러를 기억해두는 변수.
    #           (모든 재시도가 실패했을 때 마지막 에러 내용을 출력하기 위함)

    for attempt in range(maxRetry):
        # range(maxRetry) : 0, 1, 2, 3, 4 (maxRetry=5일 때) 를 차례로 반복.
        # attempt : 지금이 몇 번째 시도인지 나타내는 숫자.

        try:
            resp = requests.get(url, headers=headers, params=params, timeout=15)
            # requests.get(...) : 실제로 HTTP GET 요청을 KRX 서버에 보낸다.
            # timeout=15 : 15초 안에 응답이 없으면 포기하고 서버가 멈춰있어도 안기다림.

            resp.raise_for_status()
            # raise_for_status() : 응답 코드가 400~599(에러)면 예외를 발생시킨다.
            #                       정상(200)이면 아무 일도 안 일어나고 그냥 다음 줄로 넘어감.

            data = resp.json()
            # resp.json() : 응답 받은 텍스트(JSON 형식)를 파이썬 딕셔너리로 변환.
            # 명세서의 응답 샘플 형태: {"OutBlock_1": [ {...}, {...} ]}

            return data.get("OutBlock_1", [])
            # "OutBlock_1" 키의 값(리스트)을 꺼내서 반환.
            # 혹시 그 키가 없으면 빈 리스트를 기본값으로 반환 (에러 방지).

        except requests.exceptions.HTTPError as e:
            # HTTPError : 위 raise_for_status() 에서 발생하는 에러 (4xx, 5xx 응답).
            #             예: 인증키가 틀렸을 때, 또는 요청 형식이 잘못됐을 때.
            print(f"  [{basDd}] HTTP 오류: {e}")
            return []
            # 이런 종류의 에러는 재시도해도 똑같이 실패할 가능성이 높아서
            # 바로 포기하고 빈 리스트를 반환.

        except Exception as e:
            # 그 외의 에러 (네트워크 끊김, 타임아웃 등) → 재시도 가치가 있는 에러들.
            lastErr = e
            wait = 2 * (attempt + 1)
            # wait : 재시도 사이에 기다릴 시간(초). 시도할수록 점점 길게 기다림
            #        (1번째 실패→2초, 2번째→4초, 3번째→6초... "선형 백오프"라고 부름)
            print(f"  [retry {attempt+1}/{maxRetry}] {basDd} 오류: {e} → {wait}s 대기")
            time.sleep(wait)
            # time.sleep(wait) : 실제로 그 시간(초)만큼 코드 실행을 멈춘다.

    print(f"  [{basDd}] 최대 재시도 초과: {lastErr}")
    return []
    # for 루프를 다 돌고도(maxRetry번 다 실패) 여기 도달하면 완전히 포기하고 빈 리스트 반환.


def toFloat(value):
    """
    KRX 응답값을 안전하게 숫자(float)로 변환하는 함수.
    명세서의 응답 샘플을 보면 값이 없을 때 "-" 로 오는 경우가 있어서,
    그런 값들을 미리 걸러내고 0.0으로 바꿔주는 안전장치.
    """
    if value is None or value == "" or value == "-":
        return 0.0
        # 값이 없거나(None), 빈 문자열이거나, "-" 표시면 0.0으로 처리.

    try:
        return float(str(value).replace(",", ""))
        # str(value) : 혹시 숫자형으로 와도 문자열로 강제 변환 (replace 쓰려면 문자열 필요).
        # .replace(",", "") : "1,234,500" 같이 천단위 쉼표가 들어간 경우 쉼표 제거.
        # float(...) : 최종적으로 소수로 변환. 예) "1500" → 1500.0
    except ValueError:
        # 변환이 안 되는 이상한 값이 들어오면(예외 상황 대비)
        return 0.0
        # 에러로 멈추지 않고 그냥 0.0으로 처리해서 전체 스크립트가 안 죽게 한다.


def dateRangeList(startDate, endDate):
    """
    시작일~종료일 사이의 모든 날짜를 "YYYYMMDD" 문자열 리스트로 만들어주는 함수.
    예) dateRangeList("20260618", "20260620")
        → ["20260618", "20260619", "20260620"]
    """
    start = datetime.strptime(startDate, "%Y%m%d")
    end = datetime.strptime(endDate, "%Y%m%d")
    # datetime.strptime(문자열, 형식) : "YYYYMMDD" 형태의 문자열을
    #                                   실제 날짜(datetime) 객체로 변환.

    days = (end - start).days
    # end - start : 두 날짜의 차이를 구하면 timedelta 객체가 나온다.
    # .days : 그 차이를 "일(day) 수"로 꺼낸다. 예) 2일 차이면 2.

    return [(start + timedelta(days=i)).strftime("%Y%m%d") for i in range(days + 1)]
    # range(days + 1) : 0부터 days까지 (+1을 하는 이유: 시작일과 종료일 둘 다 포함하려고)
    # start + timedelta(days=i) : 시작일에서 i일을 더한 날짜를 구함.
    # .strftime("%Y%m%d") : 날짜 객체를 다시 "YYYYMMDD" 문자열로 변환.
    # [... for i in ...] : 이 과정을 모든 i에 대해 반복해서 리스트로 모음 .



# STEP 4 - 오늘 기준으로 "최근 며칠치"를 다시 수집할지 날짜 범위 정하기

UPDATE_DAYS = 7
# UPDATE_DAYS : 매번 최근 며칠치를 다시 긁어올지 정하는 값.
#               7로 잡으면, 혹시 일주일 동안 데이터가 안 들어온 날이 있어도
#               다음 실행 때 자동으로 채워진다 (이게 증분 적재의 안전장치).

now = datetime.now()
# now : 지금 이 순간의 날짜+시간.

startDate = (now - timedelta(days=UPDATE_DAYS)).strftime("%Y%m%d")
# now에서 UPDATE_DAYS(7)일을 뺀 날짜 → 7일 전 날짜를 "YYYYMMDD" 문자열로.

endDate = now.strftime("%Y%m%d")
# 오늘 날짜를 "YYYYMMDD" 문자열로.

targetDates = dateRangeList(startDate, endDate)
# 위에서 만든 함수로, 7일 전부터 오늘까지의 모든 날짜를 리스트로 만든다.
# 예) ["20260614", "20260615", ..., "20260621"]  (총 8일치)

print(f"수집 범위: {startDate} ~ {endDate} (최근 {UPDATE_DAYS}일, 총 {len(targetDates)}일 재수집)")
# len(targetDates) : 리스트의 길이(원소 개수) → 며칠치를 수집하는지 숫자로 보여줌.



# STEP 5 - 석유시장(oil_bydd_trd) 수집 & DB 저장

oilDtypes = {"date": Date(), "product": VARCHAR(40),
             "close": Float(), "volume": Float(), "amount": Float()}
# oilDtypes : pandas의 to_sql 이 테이블에 데이터를 넣을 때,
#             각 컬럼을 어떤 SQL 타입으로 다룰지 알려주는 매핑.
#             db_create_krx.py 에서 만든 테이블 컬럼 타입과 맞춰줘야 한다.

oilRows = []
# oilRows : 모든 날짜에서 모아온 석유 데이터를 담을 빈 리스트.

for basDd in targetDates:
    # targetDates 안의 날짜를 하나씩 꺼내서 반복 (8번 반복하게 됨, 7일+오늘).

    rows = callKrxApi(KRX_OIL_URL, basDd)
    # 그 날짜 하루치의 석유 데이터를 API로 가져온다.
    # rows 는 그날의 유종(예: 보통휘발유, 경유 등)별 데이터가 담긴 리스트.

    for r in rows:
        # 그날 받은 데이터(여러 유종)를 하나씩 꺼내서 처리.

        oilRows.append({
            "date": datetime.strptime(r["BAS_DD"], "%Y%m%d").date(),
            # r["BAS_DD"] : API 응답의 "기준일자" 값 (예: "20260620")
            # datetime.strptime(...).date() : 문자열을 실제 날짜 객체로 변환.

            "product": r["OIL_NM"],
            # r["OIL_NM"] : "유종구분" (예: "보통휘발유", "경유")

            "close": toFloat(r.get("WT_AVG_PRC")),
            # r.get("WT_AVG_PRC") : "가중평균가격_경쟁" 값을 가져와서 안전하게 숫자로 변환.

            "volume": toFloat(r.get("ACC_TRDVOL")),
            # "거래량"

            "amount": toFloat(r.get("ACC_TRDVAL")),
            # "거래대금"
        })
        # 이렇게 만든 딕셔너리 하나를 oilRows 리스트에 추가.

    time.sleep(0.2)
    # 한 날짜 처리할 때마다 0.2초씩 쉬어준다.
    # 이유: KRX 서버에 너무 빠르게 연속으로 요청을 퍼부으면
    #       서버가 차단하거나 에러를 낼 수 있어서, 적당히 속도를 늦추는 매너 코드.

oilSavedCount = 0
# oilSavedCount : 최종적으로 몇 건이 저장됐는지 기록할 변수. 일단 0으로 시작.

if oilRows:
    # oilRows 리스트에 데이터가 하나라도 있으면(빈 리스트가 아니면) 이 블록 실행.

    dfOil = pd.DataFrame(oilRows)
    # pd.DataFrame(딕셔너리 리스트) : 딕셔너리들의 리스트를 표(DataFrame) 형태로 변환.
    

    dfOil.drop_duplicates(subset=["date", "product"], keep="last", inplace=True)
    # drop_duplicates(subset=[...]) : "date"와 "product"가 똑같은 행이 여러 개 있으면 중복 제거.
    # keep="last" : 중복되면 "마지막 것"을 남긴다 (혹시 같은 날짜를 여러 번 요청해서
    #               데이터가 겹쳤을 때를 대비한 안전장치).
    # inplace=True : dfOil 자체를 바로 수정 (새 변수에 따로 안 담아도 됨).

    dfOil.to_sql("krx_oil_price", con=dbEngine, if_exists="append",
                 index=False, dtype=oilDtypes, chunksize=5000, method=upsertRows)

    # method=upsertRows    : 단순 INSERT 대신 위에서 만든 "있으면 갱신" 함수를 쓰도록 지정.
    #                         ← 이 한 줄 때문에 중복 없이 안전하게 저장된다.

    oilSavedCount = len(dfOil)
    # len(dfOil) : DataFrame의 행 개수 (몇 건을 저장했는지).

    print(f"석유 UPSERT 완료: {oilSavedCount:,}건")
    # {:,} : 숫자에 천단위 쉼표를 붙여서 보기 좋게 출력. 예) 1234 → "1,234"

else:
    print("석유 수집 데이터 없음")
    # oilRows가 아예 비어있으면(API에서 하나도 못 받았으면) 이 메시지 출력.



# STEP 6 - 배출권시장(ets_bydd_trd) 수집 & DB 저장 (석유와 똑같은 구조)

emiDtypes = {"date": Date(), "ticker": VARCHAR(20),
             "open": Float(), "high": Float(), "low": Float(),
             "close": Float(), "volume": Float()}
# 배출권 테이블 컬럼에 맞춘 타입 매핑.

emiRows = []

for basDd in targetDates:
    rows = callKrxApi(KRX_ETS_URL, basDd)
    # 이번엔 KRX_ETS_URL(배출권 API) 주소로 호출.

    for r in rows:
        emiRows.append({
            "date": datetime.strptime(r["BAS_DD"], "%Y%m%d").date(),
            "ticker": r["ISU_NM"],
            # r["ISU_NM"] : "종목명" (예: "KAU24"). 명세서에 정확히 이 이름으로 적혀있었다.

            "open": toFloat(r.get("TDD_OPNPRC")),   # 시가
            "high": toFloat(r.get("TDD_HGPRC")),    # 고가
            "low": toFloat(r.get("TDD_LWPRC")),     # 저가
            "close": toFloat(r.get("TDD_CLSPRC")),  # 종가
            "volume": toFloat(r.get("ACC_TRDVOL")), # 거래량
        })
    time.sleep(0.2)

emiSavedCount = 0
if emiRows:
    dfEmi = pd.DataFrame(emiRows)
    dfEmi.drop_duplicates(subset=["date", "ticker"], keep="last", inplace=True)
    dfEmi.to_sql("krx_emission_price", con=dbEngine, if_exists="append",
                 index=False, dtype=emiDtypes, chunksize=5000, method=upsertRows)
    emiSavedCount = len(dfEmi)
    print(f"배출권 UPSERT 완료: {emiSavedCount:,}건")
else:
    print("배출권 수집 데이터 없음")



# STEP 7 - 마무리: DB 연결 닫기 + 결과 요약 

dbEngine.dispose()
# dispose() : 더 이상 안 쓸 DB 엔진의 연결 자원을 깨끗하게 정리(해제)한다.

completedAt = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
# 끝난 시각을 기록.

print("=" * 50)
# "=" * 50 : "=" 문자를 50번 반복해서 구분선을 만든다. 예) "==================================================" 

print(f"완료: {completedAt} | 석유 {oilSavedCount:,}건 / 배출권 {emiSavedCount:,}건")
print("=" * 50)
