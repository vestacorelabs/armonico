Imports System.Security.Cryptography
Imports System.Text

' Keeps passwords and tokens out of plain text in armonico.ini.
' Windows DPAPI encrypts with a key tied to the signed-in Windows user, so the
' value can only be read back by the same user on the same computer. If the ini
' file is copied elsewhere, the secret inside it is useless.
Public Module SecretStore

    ' Extra salt so other programs using DPAPI for the same user get different output
    Private ReadOnly Entropy As Byte() = Encoding.UTF8.GetBytes("VestaCoreLabs.Armonico")

    Public Function Protect(plain As String) As String
        If String.IsNullOrEmpty(plain) Then Return ""
        Dim data = ProtectedData.Protect(Encoding.UTF8.GetBytes(plain), Entropy, DataProtectionScope.CurrentUser)
        Return "dpapi:" & Convert.ToBase64String(data)
    End Function

    ' Returns "" when the value cannot be decrypted (another user, another PC, damaged)
    Public Function Unprotect(stored As String) As String
        If String.IsNullOrEmpty(stored) Then Return ""
        If Not stored.StartsWith("dpapi:") Then Return stored
        Try
            Dim data = ProtectedData.Unprotect(Convert.FromBase64String(stored.Substring(6)), Entropy, DataProtectionScope.CurrentUser)
            Return Encoding.UTF8.GetString(data)
        Catch
            Return ""
        End Try
    End Function

End Module
