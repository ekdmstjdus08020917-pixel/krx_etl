# KRX 석유·탄소배출권 시세 ETL

KRX 오픈API를 활용해 석유시장과 탄소배출권시장의 일별 시세를 자동으로 수집하여 로컬 MySQL DB에 적재하는 ETL 파이프라인입니다. 최초 1회 과거 2년치 데이터를 백필하고, 이후 평일 매일 최근 데이터를 증분 갱신합니다.

## 시스템 구조도

KRX 오픈API에서 `basDd`(기준일자) 단위로 데이터를 요청하면 백필 스크립트는 과거 2년치를 한 번에 증분 스크립트는 매일 최근 7일치를 다시 가져와 MySQL에 UPSERT 방식으로 저장합니다. 같은 날짜·종목이 중복 저장되지 않고 항상 최신 값으로 갱신됩니다.

```
Source : KRX 오픈API (data-dbg.krx.co.kr)
  -> 석유시장 일별매매정보   (oil_bydd_trd)
  -> 배출권시장 일별매매정보 (ets_bydd_trd)
Database : MySQL 8.0 (WSL2 로컬)
Automation : crontab (평일 18:00 자동 실행)
```

## 주요 기능

- 석유시장 유종별(휘발유, 경유, 등유 등) 일별 가중평균가격, 거래량, 거래대금 수집
- 탄소배출권시장 종목별(KAU, KCU 등) 일별 시가/고가/저가/종가, 거래량 수집
- 과거 2년치 일괄 백필 (최초 1회)
- 평일 매일 최근 7일치 재수집을 통한 누락 자동 보정 (UPSERT)
- crontab 기반 완전 자동화
- 인증키, DB 비밀번호 등 민감정보는 `.env` / `secret.json`으로 분리, git에서 제외

## 수집 범위 및 적재 방식

| 구분 | Create | Read | Update |
| --- | --- | --- | --- |
| 석유 시세 | 백필/증분 스크립트가 매일 자동 수집 | DBeaver로 `krx_oil_price` 조회 | 같은 날짜·유종 재수집 시 UPSERT로 갱신 |
| 배출권 시세 | 백필/증분 스크립트가 매일 자동 수집 | DBeaver로 `krx_emission_price` 조회 | 같은 날짜·종목 재수집 시 UPSERT로 갱신 |

데이터는 `krx_oil_price`, `krx_emission_price` 두 테이블에 저장됩니다. 두 테이블 모두 `(날짜, 제품/종목)` 조합을 PRIMARY KEY로 가지므로, 동일한 날짜를 여러 번 수집해도 새로운 행이 추가되는 대신 기존 값이 최신으로 덮어써집니다.

## 기술 스택

### 수집/적재
- Python 3.12
- requests (KRX 오픈API 호출)
- pandas (수집 데이터 정리)
- SQLAlchemy + PyMySQL (DB 연동, UPSERT)

### 데이터베이스
- MySQL 8.0 (WSL2 로컬 환경)

### 인프라/자동화
- WSL2 (Ubuntu 24.04)
- crontab (일별 자동 실행)
- Git / GitHub (브랜치 기반 형상관리)

## 프로젝트 구조

```
krx_etl/
├── db_create_krx.py            # 테이블 최초 생성 (1회 실행)
├── backfill_krx_commodity.py   # 과거 2년치 백필 (1회 실행)
├── update_krx_commodity.py     # 최근 7일 증분 갱신 (crontab 매일 실행)
├── requirements.txt
├── .env                        # DB 접속 정보 (git 제외)
├── secret.json                 # KRX 인증키 (git 제외)
├── .gitignore
└── logs/                       # 일별 실행 로그 (git 제외)
```

## 실행 방법

WSL2(Ubuntu)와 Python 3.12, MySQL 8.0이 설치되어 있어야 합니다.

```
git clone https://github.com/ekdmstjdus08020917-pixel/krx-etl.git
cd krx-etl
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 환경변수 설정

`.env` 파일을 만들어 본인 로컬 DB 접속 정보를 입력합니다.

```
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=ekdms
DB_PASS=본인의_DB_비밀번호
DB_NAME=krx_etl_db
```

`secret.json` 파일을 만들어 KRX 오픈API 인증키를 입력합니다. 인증키는 [KRX OPEN API](https://openapi.krx.co.kr) 마이페이지에서 발급받습니다.

```
{
  "KRX_AUTH_KEY": "발급받은_인증키"
}
```

## 테이블 생성 및 데이터 적재

```
python db_create_krx.py              # 1. 테이블 생성 (최초 1회)
python backfill_krx_commodity.py     # 2. 과거 2년치 백필 (최초 1회, 약 10~20분 소요)
python update_krx_commodity.py       # 3. 최근 7일 증분 갱신 (수동 테스트용)
```

## 자동화 설정 (crontab)

평일 저녁 6시마다 최근 7일치를 자동으로 재수집하도록 등록합니다.

```
crontab -e
```

```
0 18 * * 1-5 /home/etldev/krx_etl/.venv/bin/python /home/etldev/krx_etl/update_krx_commodity.py >> /home/etldev/krx_etl/logs/krx_$(date +\%Y\%m\%d).log 2>&1
```

WSL이 켜져 있는 동안에만 crontab이 동작하므로, 평일 저녁 6시 즈음에는 WSL이 실행 중이어야 자동 수집이 이루어집니다.

## 데이터베이스 구조

- `krx_oil_price` : 석유시장 일별 시세 (날짜, 유종, 가격, 거래량, 거래대금)
- `krx_emission_price` : 배출권시장 일별 시세 (날짜, 종목, 시가, 고가, 저가, 종가, 거래량)

## 데이터베이스 조회 방법

DBeaver 또는 MySQL 클라이언트로 직접 접속해 확인할 수 있습니다.

```
mysql -u ekdms -p -h 127.0.0.1 krx_etl_db
```

테이블 목록을 확인합니다.

```sql
SHOW TABLES;
```

석유시장 최신 시세를 조회합니다.

```sql
SELECT * FROM krx_oil_price ORDER BY date DESC LIMIT 20;
```

배출권시장 최신 시세를 조회합니다.

```sql
SELECT * FROM krx_emission_price ORDER BY date DESC LIMIT 20;
```

수집된 데이터의 기간을 확인합니다.

```sql
SELECT MIN(date) AS 시작일, MAX(date) AS 최근일 FROM krx_oil_price;
```

## 참고

- 석유시장 데이터는 2012년 3월 30일부터, 배출권시장 데이터는 2015년 1월 12일부터 KRX가 제공합니다.
- 휴장일(주말, 공휴일)은 KRX 응답이 비어 있으며, 이는 정상 동작입니다.
- 당일 데이터는 장 마감 이후 일정 시간이 지나야 KRX 시스템에 반영되어, 실행 시점에 따라 최근 1일치가 누락될 수 있습니다. 다음 실행 시 자동으로 보정됩니다.
- DB 비밀번호와 KRX 인증키는 `.env`, `secret.json`에만 저장되며 `.gitignore`로 git 추적에서 제외됩니다.

---
2026 KRX 석유·탄소배출권 ETL. 학습용 프로젝트입니다.
