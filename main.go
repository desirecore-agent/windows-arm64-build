package main

import (
	"crypto/sha256"
	"debug/pe"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

var version = "dev"

type result struct {
	File         string `json:"file"`
	Architecture string `json:"architecture"`
	SHA256       string `json:"sha256"`
}

func verify(path, expectedSHA string) (result, error) {
	file, err := os.Open(path)
	if err != nil {
		return result{}, err
	}
	defer file.Close()

	info, err := file.Stat()
	if err != nil {
		return result{}, err
	}
	if !info.Mode().IsRegular() {
		return result{}, errors.New("输入必须是常规文件")
	}
	var magic [2]byte
	if _, err := file.ReadAt(magic[:], 0); err != nil || magic != [2]byte{'M', 'Z'} {
		return result{}, errors.New("输入不是 Windows PE 映像，缺少 MZ 文件头")
	}

	// 按打开时的文件大小限定 PE 读取范围，架构与摘要使用同一个文件句柄。
	base := filepath.Base(path)
	image, err := pe.NewFile(io.NewSectionReader(file, 0, info.Size()))
	if err != nil {
		return result{}, fmt.Errorf("无法解析 PE 映像 %q: %w", base, err)
	}
	defer image.Close()
	if image.Machine != pe.IMAGE_FILE_MACHINE_ARM64 {
		return result{}, fmt.Errorf("%q 的 PE Machine 为 0x%04x，期望 ARM64 (0xaa64)", base, image.Machine)
	}
	if _, isPE32Plus := image.OptionalHeader.(*pe.OptionalHeader64); !isPE32Plus || image.Characteristics&pe.IMAGE_FILE_EXECUTABLE_IMAGE == 0 {
		return result{}, fmt.Errorf("%q 必须为可执行 PE32+ 映像", base)
	}

	digest := sha256.New()
	if _, err := io.Copy(digest, file); err != nil {
		return result{}, fmt.Errorf("无法计算 %q 的 SHA-256: %w", base, err)
	}
	actualSHA := hex.EncodeToString(digest.Sum(nil))
	if expectedSHA != "" && expectedSHA != actualSHA {
		return result{}, fmt.Errorf("%q 的 SHA-256 不匹配，实际 %s，期望 %s", base, actualSHA, expectedSHA)
	}
	return result{File: base, Architecture: "arm64", SHA256: actualSHA}, nil
}

func run(args []string, stdout, stderr io.Writer) int {
	flags := flag.NewFlagSet("arm64-package-check", flag.ContinueOnError)
	flags.SetOutput(stderr)
	path := flags.String("file", "", "待检查的 Windows EXE、DLL 或原生模块路径")
	expectedSHA := flags.String("sha256", "", "预期 SHA-256，64 位小写十六进制")
	jsonOutput := flags.Bool("json", false, "以 JSON 输出验证结果")
	showVersion := flags.Bool("version", false, "输出工具版本")
	if err := flags.Parse(args); err != nil {
		if errors.Is(err, flag.ErrHelp) {
			return 0
		}
		return 2
	}
	if flags.NArg() != 0 {
		fmt.Fprintln(stderr, "不接受位置参数，请使用 --file 指定文件")
		return 2
	}
	if *showVersion {
		if flags.NFlag() != 1 {
			fmt.Fprintln(stderr, "--version 必须单独使用")
			return 2
		}
		if _, err := fmt.Fprintln(stdout, version); err != nil {
			fmt.Fprintln(stderr, err)
			return 1
		}
		return 0
	}
	if *path == "" {
		fmt.Fprintln(stderr, "缺少 --file")
		return 2
	}
	var hasSHA bool
	flags.Visit(func(option *flag.Flag) {
		if option.Name == "sha256" {
			hasSHA = true
		}
	})
	if hasSHA {
		if _, err := hex.DecodeString(*expectedSHA); len(*expectedSHA) != sha256.Size*2 || err != nil || *expectedSHA != strings.ToLower(*expectedSHA) {
			fmt.Fprintln(stderr, "--sha256 必须是 64 位小写十六进制")
			return 2
		}
	}

	verified, err := verify(*path, *expectedSHA)
	if err == nil {
		if *jsonOutput {
			err = json.NewEncoder(stdout).Encode(verified)
		} else {
			_, err = fmt.Fprintf(stdout, "%s  %s  %s\n", verified.Architecture, verified.SHA256, verified.File)
		}
	}
	if err != nil {
		fmt.Fprintln(stderr, err)
		return 1
	}
	return 0
}

func main() {
	os.Exit(run(os.Args[1:], os.Stdout, os.Stderr))
}
