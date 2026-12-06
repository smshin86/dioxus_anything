# Dioxus Anything

기존 프로젝트에서 기능 하나를 골라 Dioxus Web 화면으로 옮기고, 같은 입력으로 원본과 전환 결과를 비교하는 CLI입니다. 생성된 화면은 Dioxus 0.7.10으로 서버에서 렌더링되고, 기존 기능은 HTTP 또는 실행 명령으로 호출합니다.

`analyze`는 Java, PHP, Go, Rust, JS/TS, Python 등 프로젝트의 매니페스트를 찾습니다. 프로젝트 유형을 판별하지 못해도 아래 두 인터페이스 중 하나로 연결할 수 있습니다.

- **HTTP JSON**은 읽기 전용 GET 엔드포인트에 쿼리 문자열로 입력을 전달합니다. 성공과 오류 모두 JSON을 반환해야 하며, 비교할 때 HTTP 상태 코드도 확인합니다.
- **명령 JSON**은 원본 프로젝트 폴더에서 지정한 실행 파일과 고정 인수를 실행합니다. 입력은 UTF-8 stdin으로 그대로 전달되고, stdout은 JSON 값 하나를 반환해야 합니다. 비교할 때 프로세스 종료 코드도 확인합니다. Java·PHP·Go·Rust를 포함해 실행 가능한 명령을 제공하는 언어에 같은 방식을 적용할 수 있습니다.

전체 앱 전환은 먼저 대상 저장소의 `ref/<source-name>`에 원본을 고정하고 서비스 분석과 전환 계획을 세운 뒤 구현합니다. [Dioxus Anything 스킬](skills/dioxus-anything/SKILL.md)의 [원본 준비·분석 절차](skills/dioxus-anything/references/source-analysis.md)를 따릅니다. 메인 에이전트는 [심층 분석과 전환 준비](skills/dioxus-anything/references/coverage-review.md)에 따라 소스·원본 실행·지원 자료를 독립적으로 조사합니다. 발견한 진입점과 상태별 사용자 여정을 전환 작업에 연결하고, 발견 목록을 조사표와 대조한 뒤 전체 구현 준비를 판정합니다.

## Codex 실행 전 훅

저장소의 `PreToolUse` 훅은 지원되는 Bash, `apply_patch`, MCP 도구의 입력에서 지정된 비밀 키 형식을 검사하고 일치하면 실행을 거부합니다. 거부 사유에는 입력값을 넣지 않습니다. 프로세스가 파일을 읽어 출력하는 경우와 이미 열린 실행 세션으로 입력을 보낼 때는 이 입력 검사가 적용되지 않으므로, 작업 중에는 비밀 값을 명령·패치·로그에 넣지 않습니다.

Codex가 프로젝트 설정을 신뢰하는 상태에서 `/hooks`로 이 훅의 현재 정의를 검토하고 신뢰해야 실행됩니다. [Codex Hooks](https://learn.chatgpt.com/docs/hooks)

## 실행

저장소 루트에서 빌드합니다.

```sh
cargo build --locked
./target/debug/dioxus-anything analyze ./examples/rust-cli-to-dioxus
```

### 기존 HTTP 기능 연결

기존 서버를 먼저 실행합니다. 예를 들어 `http://127.0.0.1:8000/quote?quantity=10`에서 견적을 반환한다면 다음과 같이 기록하고 Dioxus 앱을 생성합니다.

```sh
./target/debug/dioxus-anything record \
  --url http://127.0.0.1:8000/quote --query quantity \
  --case 1 --case 10 --case invalid --out quote-baseline.json

./target/debug/dioxus-anything convert ./existing-project \
  --url http://127.0.0.1:8000/quote --query quantity \
  --label 'Quote calculator' --out quote-dioxus

cargo run --locked --manifest-path quote-dioxus/Cargo.toml
```

브라우저에서 `http://127.0.0.1:8080`을 열어 입력을 제출합니다. 다른 터미널에서 원본 기록을 재생합니다.

```sh
./target/debug/dioxus-anything verify quote-baseline.json --app http://127.0.0.1:8080
```

### 실행 명령 연결

동봉된 예제는 stdin으로 텍스트를 받아 단어 수를 JSON으로 제공합니다. 다른 런타임도 실행 프로그램과 고정 인수만 바꿔 연결합니다.

```sh
./target/debug/dioxus-anything record \
  --project ./examples/command-json --program python3 \
  --case 'hello world' --case= --out text-baseline.json -- summarize.py

./target/debug/dioxus-anything convert ./examples/command-json \
  --program python3 --label 'Text summary' --out text-dioxus -- summarize.py

cargo run --locked --manifest-path text-dioxus/Cargo.toml
```

```sh
./target/debug/dioxus-anything verify text-baseline.json --app http://127.0.0.1:8080
```

생성된 앱은 기본적으로 로컬에서 실행됩니다. `DIOXUS_ANYTHING_BIND`로 주소를 지정할 수 있습니다. 명령 모드에는 직접 검토한 읽기 전용 명령을 사용합니다. 생성 앱은 원본 실행 파일과 런타임을 그대로 사용하며, 작업 디렉터리를 `operation.json`에 기록합니다. 응답은 최대 1 MiB, 원본 호출 제한 시간은 15초입니다.

### 프로파일링

```sh
./target/debug/dioxus-anything profile --project ./existing-project -- python3 app.py
./target/debug/dioxus-anything profile --profiler native -- ./target/release/my-rust-app
```

첫 명령은 설치된 `fast-anything scan --json`을 호출합니다. 실제 성능 조사는 원본의 대표 실행 명령으로 교체해 실행합니다. `--profiler native`는 설치된 `samply`에 네이티브 실행 파일을 넘깁니다. 변경 후에는 `verify`와 같은 워크로드의 프로파일링을 다시 실행합니다.

## 범위와 검증

현재 변환 단위는 문자열 입력 하나를 받아 JSON을 돌려주는 기능입니다. 프레임워크별 화면 재작성, 인증 흐름 이전, 영속 데이터 이전은 후속 단계입니다. 기존 Rust 로직을 Dioxus 컴포넌트가 crate로 직접 재사용하는 구조는 [Rust 예제](examples/rust-cli-to-dioxus/dioxus-ui/src/main.rs)에 있습니다.

```sh
cargo test --locked
python3 tests/smoke.py
python3 examples/rust-cli-to-dioxus/verify.py
```
