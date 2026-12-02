package main

import (
	"bytes"
	"crypto/sha256"
	"debug/pe"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func writePE(t *testing.T, machine uint16, optionalHeader any, characteristics uint16) (string, string) {
	t.Helper()
	const ntHeaderOffset = 64
	var data bytes.Buffer
	dosHeader := make([]byte, ntHeaderOffset)
	copy(dosHeader, "MZ")
	binary.LittleEndian.PutUint32(dosHeader[0x3c:], ntHeaderOffset)
	data.Write(dosHeader)
	data.WriteString("PE\x00\x00")
	write := func(value any) {
		t.Helper()
		if err := binary.Write(&data, binary.LittleEndian, value); err != nil {
			t.Fatal(err)
		}
	}
	write(pe.FileHeader{
		Machine:              machine,
		SizeOfOptionalHeader: uint16(binary.Size(optionalHeader)),
		Characteristics:      characteristics,
	})
	write(optionalHeader)
	path := filepath.Join(t.TempDir(), "ARM64 示例 PE.exe")
	if err := os.WriteFile(path, data.Bytes(), 0o600); err != nil {
		t.Fatal(err)
	}
	return path, fmt.Sprintf("%x", sha256.Sum256(data.Bytes()))
}

func invoke(args ...string) (int, string, string) {
	var stdout, stderr bytes.Buffer
	code := run(args, &stdout, &stderr)
	return code, stdout.String(), stderr.String()
}

func TestVerifyARM64ImageAndSHA256(t *testing.T) {
	path, digest := writePE(t, pe.IMAGE_FILE_MACHINE_ARM64, pe.OptionalHeader64{Magic: 0x20b, NumberOfRvaAndSizes: 16}, pe.IMAGE_FILE_EXECUTABLE_IMAGE)
	code, stdout, stderr := invoke("--file", path, "--sha256", digest, "--json")
	if code != 0 || stderr != "" {
		t.Fatalf("验证退出 %d，输出 %q，错误 %q", code, stdout, stderr)
	}
	var got result
	if err := json.Unmarshal([]byte(stdout), &got); err != nil {
		t.Fatal(err)
	}
	if want := (result{File: filepath.Base(path), Architecture: "arm64", SHA256: digest}); got != want {
		t.Fatalf("结果 = %+v，期望 %+v", got, want)
	}
	code, stdout, stderr = invoke("--file", path)
	if code != 0 || stderr != "" || !strings.Contains(stdout, digest) {
		t.Fatalf("省略摘要检查退出 %d，输出 %q，错误 %q", code, stdout, stderr)
	}
}

func TestRejectDifferentArchitecture(t *testing.T) {
	path, _ := writePE(t, pe.IMAGE_FILE_MACHINE_AMD64, pe.OptionalHeader64{Magic: 0x20b, NumberOfRvaAndSizes: 16}, pe.IMAGE_FILE_EXECUTABLE_IMAGE)
	code, stdout, stderr := invoke("--file", path, "--json")
	if code != 1 || stdout != "" || !strings.Contains(stderr, "0x8664") {
		t.Fatalf("x64 校验退出 %d，输出 %q，错误 %q", code, stdout, stderr)
	}
}

func TestRejectPE32AndNonExecutableImage(t *testing.T) {
	for _, test := range []struct {
		name            string
		header          any
		characteristics uint16
	}{
		{"PE32", pe.OptionalHeader32{Magic: 0x10b, NumberOfRvaAndSizes: 16}, pe.IMAGE_FILE_EXECUTABLE_IMAGE},
		{"不能执行的 PE32+", pe.OptionalHeader64{Magic: 0x20b, NumberOfRvaAndSizes: 16}, 0},
	} {
		t.Run(test.name, func(t *testing.T) {
			path, _ := writePE(t, pe.IMAGE_FILE_MACHINE_ARM64, test.header, test.characteristics)
			code, stdout, stderr := invoke("--file", path)
			if code != 1 || stdout != "" || !strings.Contains(stderr, "PE32+") {
				t.Fatalf("无效 PE 校验退出 %d，输出 %q，错误 %q", code, stdout, stderr)
			}
		})
	}
}

func TestRejectDigestMismatch(t *testing.T) {
	path, _ := writePE(t, pe.IMAGE_FILE_MACHINE_ARM64, pe.OptionalHeader64{Magic: 0x20b, NumberOfRvaAndSizes: 16}, pe.IMAGE_FILE_EXECUTABLE_IMAGE)
	code, stdout, stderr := invoke("--file", path, "--sha256", strings.Repeat("0", 64))
	if code != 1 || stdout != "" || !strings.Contains(stderr, "SHA-256 不匹配") {
		t.Fatalf("错误摘要校验退出 %d，输出 %q，错误 %q", code, stdout, stderr)
	}
}

func TestRejectUnreadableOrMalformedInput(t *testing.T) {
	parent := t.TempDir()
	incomplete := filepath.Join(parent, "incomplete.exe")
	if err := os.WriteFile(incomplete, []byte("MZ"), 0o600); err != nil {
		t.Fatal(err)
	}
	wrong := filepath.Join(parent, "fake.exe")
	if err := os.WriteFile(wrong, []byte("plain text"), 0o600); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{parent, incomplete, wrong, filepath.Join(parent, "missing.exe")} {
		code, stdout, stderr := invoke("--file", path)
		if code != 1 || stdout != "" || stderr == "" {
			t.Fatalf("%q 校验退出 %d，输出 %q，错误 %q", path, code, stdout, stderr)
		}
	}
}

func TestArgumentsAndVersion(t *testing.T) {
	for _, args := range [][]string{
		nil,
		{"--file", "fixture.exe", "--sha256", ""},
		{"--file", "fixture.exe", "--sha256", strings.Repeat("A", 64)},
		{"--file", "fixture.exe", "--sha256", strings.Repeat("g", 64)},
		{"--file", "fixture.exe", "--sha256", "abc"},
		{"--file", "fixture.exe", "positional"},
		{"--version", "--json"},
		{"--unknown-option"},
	} {
		code, stdout, stderr := invoke(args...)
		if code != 2 || stdout != "" || stderr == "" {
			t.Fatalf("参数 %q 退出 %d，输出 %q，错误 %q", args, code, stdout, stderr)
		}
	}
	code, stdout, stderr := invoke("--version")
	if code != 0 || stdout != version+"\n" || stderr != "" {
		t.Fatalf("查询版本退出 %d，输出 %q，错误 %q", code, stdout, stderr)
	}
}
