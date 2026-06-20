# -*- coding: utf-8 -*-
"""
KRX 석유·배출권 시세 테이블 생성 — 최초 1회만 실행하면 되는 스크립트.

엑셀로 "빈 시트에 컬럼 제목만 적어두는 것"과 같은 작업.
실제 데이터를 넣는 건 update_krx_commodity.py 가 따로할 예정 
이 파일은 "데이터를 담을 그릇(테이블)"을 미리 만들어두는 역할만 함. 
"""

import os
# os : 파일 경로, 운영체제(폴더 위치 등)를 다루는 파이썬 표준 모듈.
#      여기서는 "이 파일이 어디에 있는지" 알아내는 데 씀
import sys
# sys : 파이썬 인터프리터 관련 기능을 다루는 모듈.
#      여기서는 "다른 폴더에 있는 모듈도 import 할 수 있게 경로를 추가"하는 데 씀

# ── 1. 지금 이 파일이 있는 폴더 경로를 구한다 ───────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# os.path.abspath(__file__)  → 이 파일의 "절대 경로" (예: /home/etldev/krx_etl/db_create_krx.py)
# os.path.dirname(...)       → 그 경로에서 "파일명을 떼고 폴더 경로만" 남긴다
#                               (예: /home/etldev/krx_etl)
# 이렇게 하는 이유: 이 스크립트를 어느 위치에서 실행하든
#                   항상 "자기 자신이 있는 폴더"를 기준으로 .env 를 찾게 만들기 위함.
#                   (경로를 하드코딩하지 않아서 다른 컴퓨터에서도 그대로 동작가능하다고 함)

os.chdir(BASE_DIR)
# os.chdir(...) : 현재 작업 폴더(working directory)를 BASE_DIR 로 바꾼다.
#                 "지금부터 이 폴더 안에서 작업한다"고 파이썬에게 알려주는 것.

sys.path.insert(0, BASE_DIR)
# sys.path : 파이썬이 import 할 때 모듈을 찾아보는 폴더 목록.
# 맨 앞(0번 위치)에 BASE_DIR 를 추가 → 이 폴더 안의 다른 .py 파일도
# import 할 수 있게 된다. (지금은 쓰지않는데 공통 모듈을 만들면 필요해진다고함)

# ── 2. .env 파일 읽어서 환경변수로 등록 ──────────────────
try:
    from dotenv import load_dotenv
    # python-dotenv 패키지의 load_dotenv 함수를 가져온다.
    # 이 함수는 .env 파일(KEY=VALUE 형식)을 읽어서
    # os.environ(환경변수) 에 자동으로 등록해주는 역할을 한다.
    load_dotenv(os.path.join(BASE_DIR, ".env"))
    # os.path.join(BASE_DIR, ".env") → "폴더경로 + .env" 를 합쳐서 전체 경로를 만든다.
    # 예: /home/etldev/krx_etl/.env
except ImportError:
    # python-dotenv 패키지가 설치되어 있지 않으면 ImportError 가 발생하는데
    # 그래도 프로그램이 멈추지 않고 그냥 넘어가게 만든다 (pass).
    # 이유: 환경변수를 다른 방법(예: 시스템 환경변수)으로 이미 설정해놨을 수도 있어서
    #       이 패키지가 없어도 무조건 죽지는 않게 안전장치를 둔 것.
    pass

from sqlalchemy import create_engine, text
# sqlalchemy : 파이썬에서 데이터베이스(MySQL 등)에 접속하고 SQL을 실행하게 해주는 라이브러리.
# create_engine : DB 접속 정보를 가지고 "연결 통로(엔진)"를 만드는 함수.
# text         : 순수 SQL 문자열을 sqlalchemy가 실행할 수 있는 형태로 감싸주는 함수.
#                (그냥 SQL 문자열을 바로 실행하면 최신 sqlalchemy 에서 경고/에러가 나서
#                 text()로 감싸주는 게 정석적인 방법이라고함)

# ── 3. DB 접속 정보를 환경변수에서 꺼내오기 ─────────────────────────
DB_HOST = os.getenv("DB_HOST", "localhost")
# os.getenv("키이름", "기본값") : 환경변수에서 값을 꺼낸다.
# .env 에 DB_HOST=0.0.0.0 이라고 적어놨다면 그 값을 가져오고,
# 혹시 .env 에 없으면 "localhost" 를 기본값으로 사용한다 (에러 안 나게 하는 안전장치).

DB_PORT = int(os.getenv("DB_PORT", 3306))
# .env 의 값은 항상 "문자열"로 들어오기 때문에 포트 번호처럼 숫자가 필요한 곳은
# int(...) 로 감싸서 정수로 변환해줘야 한다. (안 하면 나중에 타입 에러 날 수 있음)

DB_USER = os.getenv("DB_USER", "")
DB_PASS = os.getenv("DB_PASS", "")
DB_NAME = os.getenv("DB_NAME", "")
# 사용자명/비밀번호/DB이름도 마찬가지로 .env 에서 가져온다.
# 기본값을 빈 문자열("")로 둔 이유: 혹시 설정을 안 했을 때 일단 빈 값으로
# 시도해보고 실패하면 아래 try-except 에서 에러 메시지로 알려주려고

# ── 4. 테이블 이름을 변수로 미리 정의 ───────────────────────────────
TBL_OIL = "krx_oil_price"
TBL_EMISSION = "krx_emission_price"
# 테이블 이름을 변수에 담아두는 이유:
#   나중에 테이블명을 바꿔야 할 때 이 두 줄만 고치면 전체 코드가 다 따라가게 하기 위함.
#   (코드 여기저기 직접 "krx_oil_price" 라고 해두면 나중에 일일이 찾아 고쳐야 해서 번거롭다고함.)

# ── 5. 테이블을 만드는 SQL문 (DDL: Data Definition Language) ────────
CREATE_OIL_SQL = f"""
CREATE TABLE IF NOT EXISTS `{TBL_OIL}` (
    `date`     DATE          NOT NULL,
    `product`  VARCHAR(40)   NOT NULL,
    `close`    DOUBLE,
    `volume`   DOUBLE,
    `amount`   DOUBLE,
    PRIMARY KEY (`date`, `product`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""
# CREATE TABLE IF NOT EXISTS  → "이 테이블이 이미 있으면 아무것도 하지 말고,
#                                없으면 새로 만들어라" (중복 실행해도 에러 안 남)
# `date` DATE NOT NULL        → 날짜 컬럼, 비어있으면 안 됨(NOT NULL)
# `product` VARCHAR(40)       → 유종 이름(예: "보통휘발유") 저장, 최대 40자
# `close` DOUBLE              → 가격(가중평균가격), 소수점 있을 수 있어서 DOUBLE
# `volume` DOUBLE             → 거래량
# `amount` DOUBLE             → 거래대금
# PRIMARY KEY (`date`, `product`)
#   → "날짜 + 제품명" 조합이 같은 행은 단 하나만 존재할 수 있다는 규칙.
#      이 규칙이 있어야 나중에 update_krx_commodity.py 에서
#     "이미 있으면 덮어쓰기, 없으면 새로 추가"(UPSERT)가 가능해진다.
# ENGINE=InnoDB               → MySQL의 저장 방식 중 하나, 트랜잭션을 지원해서 안전함
# DEFAULT CHARSET=utf8mb4     → 한글 등 유니코드 문자를 깨짐 없이 저장하기 위한 문자셋

CREATE_EMISSION_SQL = f"""
CREATE TABLE IF NOT EXISTS `{TBL_EMISSION}` (
    `date`    DATE          NOT NULL,
    `ticker`  VARCHAR(20)   NOT NULL,
    `open`    DOUBLE,
    `high`    DOUBLE,
    `low`     DOUBLE,
    `close`   DOUBLE,
    `volume`  DOUBLE,
    PRIMARY KEY (`date`, `ticker`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""
# 배출권 테이블은 종목(ticker, 예: "KAU24")별로 시가/고가/저가/종가/거래량을 저장.
# 구조는 석유 테이블과 똑같은 원리이고 컬럼만 종목 시세에 맞게 다르게 구성.

# ── 6. 실제로 실행되는 부분 ─────────────────────────────────────────
if __name__ == "__main__":
    # 이 줄의 의미: "이 파일을 직접 실행했을 때만" 아래 코드가 동작하게 한다.
    # (만약 이 파일을 다른 파일에서 import 해서 쓴다면 아래 코드는 자동으로 실행되지 않는다고함.)
    # 파이썬의 안전장치 패턴.

    connStr = f"mysql+pymysql://{DB_USER}:{DB_PASS}@{DB_HOST}:{DB_PORT}/{DB_NAME}?charset=utf8mb4"
    # DB 접속 주소를 만드는 줄.
    # 형식: "DB종류+드라이버://사용자:비밀번호@호스트:포트/DB이름?옵션"
    # mysql+pymysql → "MySQL DB에, pymysql 이라는 파이썬 라이브러리로 접속하겠다"는 뜻


    engine = create_engine(connStr, echo=False)
    # create_engine(...) : 위에서 만든 접속 주소로 "DB와 통신할 수 있는 통로"를 만든다.
    #                       아직 실제로 연결되는 건 아니고, "연결 준비"만 해두는 단계.
    # echo=False : True로 바꾸면 sqlalchemy가 실행하는 모든 SQL을 화면에 출력해줌
    #              (디버깅할 때 유용하지만 평소엔 너무 시끄러워서 False로 둔다고한다.)

    try:
        # try-except : "에러가 나도 프로그램이 갑자기 죽지 않고
        #               에러 내용을 사람이 읽을 수 있게 출력하도록" 감싸는 안전장치.

        with engine.connect() as conn:
            # engine.connect() : 실제로 DB에 연결을 시도한다.
            # with ... as conn : "이 블록이 끝나면 연결을 자동으로 닫아준다"는 문법.
            #                     (연결을 깜빡하고 안 닫으면 자원이 계속 쌓여서 문제가 됨,
            #                      with 문이 이걸 자동으로 처리해준다고한다.)

            ver = conn.execute(text("SELECT VERSION()")).fetchone()[0]
            # conn.execute(...) : SQL을 실제로 실행한다.
            # text("SELECT VERSION()") : "지금 연결된 MySQL 버전이 뭔지" 물어보는 SQL.
            # .fetchone() : 결과를 한 줄(행) 가져온다. 예: ("8.0.46",)  ← 튜플 형태
            # [0]         : 그 튜플의 첫 번째 값만 꺼낸다. 예: "8.0.46"
            # 단순히 "DB 연결이 진짜 잘 됐는지" 확인하는 테스트 겸
            #                 버전 정보를 화면에 보여주기 위함.

            print(f"DB 연결 성공 (MySQL {ver})")
            # f"..." : f-string. 문자열 안에 {변수}를 넣으면 그 변수 값으로 자동 치환됨.
            #          예: ver 가 "8.0.46" 이면 → "DB 연결 성공 (MySQL 8.0.46)" 출력

            conn.execute(text(CREATE_OIL_SQL))
            # 위에서 만들어둔 "석유 테이블 생성" SQL을 실제로 실행.
            print(f"  [{TBL_OIL}] 테이블 생성/확인 완료")

            conn.execute(text(CREATE_EMISSION_SQL))
            # "배출권 테이블 생성" SQL 실행.
            print(f"  [{TBL_EMISSION}] 테이블 생성/확인 완료")

            conn.commit()
            # commit() : 지금까지 실행한 변경사항(테이블 생성)을 DB에 "최종 확정"한다.
            #            commit을 안 하면 변경사항이 임시 상태로만 남아있고
            #            실제로 DB에 영구 반영되지 않을 수 있다 (DB 엔진에 따라 다름).
            #            "저장하기" 버튼을 누르는 것과 비슷한 개념.

        print("모든 테이블 생성 완료!")
        # with 블록을 빠져나오면 연결이 자동으로 닫히면서 마지막 완료 메시지를 출력.

    except Exception as e:
        # Exception as e : 위 try 블록에서 어떤 종류의 에러든 발생하면 여기로 와서
        #                   e 라는 변수에 그 에러 내용을 담아준다.

        print(f"오류 발생: {e}")
        # 에러 내용을 사람이 읽을 수 있는 메시지로 출력.
        # 예: "오류 발생: (pymysql.err.OperationalError) ... Access denied ..."
        #     → 이런 메시지가 나오면 .env 의 비밀번호나 DB 이름이 틀렸다는 뜻일 가능성이 높음.

        raise
        # raise : 잡았던 에러를 다시 던진다(re-raise).
        # 이유: print로 에러 내용은 보여줬지만 프로그램 자체는 "실패했다"는 걸
        #       파이썬에게도 명확히 알려서 스크립트가 비정상 종료되도록 하기 위함.
        #       (이게 없으면 에러가 났는데도 프로그램이 "성공"으로 끝난 것처럼 보일 수 있다고함.)
